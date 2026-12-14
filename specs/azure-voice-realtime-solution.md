# Giải pháp giọng nói thời gian thực, chỉ triển khai trên Azure (`RF-36`, đề xuất)

**Ngày viết:** 2026-12-14
**Trạng thái:** `PROPOSED`. Chưa có code. Repo hiện **chưa có** luồng giọng nói (STT/TTS). Các adapter trong `apps/api/sanad_api/model_adapter/` cũng chưa hỗ trợ streaming.
**Liên quan:** [azure-latency-improve.md](azure-latency-improve.md) (`RF-35`, Vercel + Azure), [azure-service-guide.md](azure-service-guide.md), [azure-key-vault.md](azure-key-vault.md).
**Phạm vi:** Bản demo dùng dữ liệu tổng hợp (`synthetic data only`). Tài liệu này không thay đổi quy tắc lâm sàng (`CLINICAL_TBD`). Nó cũng không thay cho quyết định cư trú dữ liệu khi chạy pilot thật tại UAE.

---

## 1. Tóm tắt

Độ trễ giảm nhờ chạy streaming từ đầu đến cuối, gồm ba chặng nối tiếp **STT → LLM → TTS**. Mỗi chặng bắt đầu ngay khi chặng trước có dữ liệu, không đợi chặng trước làm xong:

1. **Azure Speech streaming STT** trả kết quả tạm (partial, sự kiện `Recognizing`) trong lúc người dùng còn đang nói. Kết quả cuối (sự kiện `Recognized`) đến ngay sau khi hết câu.
2. **Azure OpenAI streaming** (`stream=true`) trả từng token. Khi gom đủ một câu và câu đó qua kiểm tra, câu được chuyển ngay sang TTS.
3. **Azure Speech TTS input text streaming** (WebSocket v2) nhận từng đoạn văn bản và trả từng đoạn âm thanh. Trình duyệt phát ngay đoạn âm thanh đầu tiên.
4. **Cùng một region** cho mọi dịch vụ. **WebSocket giữ kết nối** suốt phiên thoại, và kết nối tới Speech được mở sẵn và tái sử dụng.
5. **VAD** (phát hiện giọng nói) ở trình duyệt, kết hợp ngưỡng im lặng ngắn ở Speech, giúp cắt bớt khoảng chờ cuối câu.

**Mục tiêu (cần đo, chưa phải số đã đo):**

| Chỉ số | Trước (ước tính, luồng tuần tự) | Mục tiêu sau |
|---|---|---|
| Chữ đầu tiên hiện lên (caption partial) | Không có | ≤ 300 ms sau khi bắt đầu nói |
| Từ lúc hết câu đến lúc nghe âm thanh đầu tiên (p50) | 3–6 s | **≤ 1.0 s** |
| Như trên (p95) | 5–8 s | ≤ 1.5 s |
| Câu trả lời đã tổng hợp sẵn (catalogue, cache âm thanh) | 3–6 s | **≈ 500 ms** |

Con số "~500 ms – 1 s" chỉ đúng khi tách hai trường hợp. Khoảng **500 ms** dành cho phản hồi đầu tiên: caption, hoặc câu trả lời catalogue có âm thanh đã tổng hợp và cache sẵn. Khoảng **≤ 1 s** dành cho câu do LLM sinh ra. Phải chờ im lặng cuối câu (khoảng 300–500 ms) rồi mới chốt được câu, nên câu do LLM sinh ra khó xuống dưới 800 ms.

---

## 2. Vì sao luồng cũ chậm (luồng tuần tự điển hình)

```mermaid
flowchart LR
    A["Ghi âm toàn bộ<br/>(đợi người dùng bấm dừng)"] --> B["Upload file audio"]
    B --> C["STT cả file<br/>(REST, batch/short audio)"]
    C --> D["LLM trả lời đầy đủ<br/>(không stream)"]
    D --> E["TTS cả đoạn"]
    E --> F["Tải file audio về, phát"]
```

Mỗi mũi tên là một lần chờ chặng trước **làm xong hẳn**. Thêm vào đó:
- Mỗi request phải bắt tay TCP/TLS lại từ đầu.
- Dịch vụ nằm khác region. `RF-35` từng ghi nhận Vercel chạy ở `iad1` trong khi Azure OpenAI ở `uaenorth`.
- Phải đợi người dùng bấm dừng, hoặc đợi ngưỡng im lặng mặc định (dài) mới biết hết câu.

---

## 3. Kiến trúc đích, chỉ dùng Azure

```mermaid
flowchart LR
    subgraph Client["Trình duyệt (apps/web)"]
        Mic["Micro + VAD<br/>(Silero VAD / WebRTC VAD, WASM)"]
        Player["Phát audio streaming<br/>(Web Audio / MSE)"]
    end

    subgraph Azure["Azure, 1 region (mặc định UAE North, xác minh trong subscription)"]
        FD["Azure Front Door<br/>(TLS, WAF, WebSocket)"]
        SWA["Static Web Apps<br/>(apps/web dist/)"]
        ACA["Azure Container Apps<br/>FastAPI + WebSocket /voice<br/>minReplicas ≥ 1"]
        STT["Azure AI Speech<br/>STT streaming"]
        TTS["Azure AI Speech<br/>TTS WebSocket v2"]
        AOAI["Azure OpenAI<br/>Standard (regional) deployment<br/>stream=true"]
        PG[("PostgreSQL Flexible Server")]
        KV[("Key Vault<br/>Managed Identity")]
        AI["Application Insights<br/>(chỉ số ms, không nội dung)"]
    end

    Mic -- "WSS: audio PCM 16 kHz" --> FD --> ACA
    ACA -- "đẩy audio liên tục" --> STT
    STT -- "partial / final" --> ACA
    ACA -- "prompt đã redact" --> AOAI
    AOAI -- "token stream" --> ACA
    ACA -- "câu đã qua gate" --> TTS
    TTS -- "audio chunks" --> ACA
    ACA -- "WSS: caption + audio" --> FD --> Player
    Client --> SWA
    ACA --> PG
    ACA -. "1 lần khi khởi động" .-> KV
    ACA -.-> AI
```

### 3.1 Danh sách dịch vụ

| Thành phần | Dịch vụ Azure | Cấu hình chính cho độ trễ | Thay cho |
|---|---|---|---|
| Web tĩnh | Azure Static Web Apps (hoặc Blob + Front Door) | Cache dài cho asset có hash. `no-cache` cho `index.html` và `sw.js` | Vercel CDN |
| API + WebSocket | **Azure Container Apps** (phương án dự phòng: App Service Linux, bật WebSockets) | `minReplicas: 1` để tránh cold start. Bật session affinity cho WebSocket. Đặt timeout idle của ingress đủ dài cho một phiên thoại | Vercel Python function |
| Cổng vào | Azure Front Door Standard | Bật WebSocket. WAF ở chế độ phát hiện. Chỉ một origin | — |
| STT | Azure AI Speech, real-time STT | Bật partial results. `Speech_SegmentationSilenceTimeoutMs` khoảng 400–500 ms, hoặc `Speech_SegmentationStrategy=Semantic` | — |
| LLM | Azure OpenAI, **Standard (regional)** | `stream=true`. Prompt ngắn, giới hạn `max_tokens`. Tái sử dụng client HTTP | Azure OpenAI (giữ nguyên) |
| TTS | Azure AI Speech, TTS | Endpoint `wss://{region}.tts.speech.microsoft.com/cognitiveservices/websocket/v2`. Kết nối mở sẵn và đặt trong pool | — |
| Database | Azure Database for PostgreSQL Flexible Server, **cùng region** | Pool kết nối thường trực. Không còn giới hạn của serverless | Supabase |
| Secret | Key Vault + Managed Identity | Đọc một lần khi container khởi động, không đọc theo từng request | Key Vault qua `ClientSecretCredential` |
| Theo dõi | Application Insights (workspace-based, endpoint theo region) | Chỉ ghi các mốc thời gian (ms) | Header `Server-Timing` |

**Vì sao chọn Container Apps:** dịch vụ hỗ trợ WebSocket lâu dài, giữ được instance nóng, và chạy được Speech SDK cho Python (cần thư viện native). Function serverless kiểu Vercel không giữ được WebSocket suốt một phiên thoại.

**Vì sao chưa dùng Voice Live API:** Voice Live gộp sẵn STT, LLM, TTS và VAD ngữ nghĩa, nên là phương án đơn giản nhất. Tuy nhiên tài liệu Microsoft ghi rằng với Voice Live, việc xử lý **có thể diễn ra ngoài region của resource**. Điều này mâu thuẫn với yêu cầu cư trú dữ liệu ([azure-service-guide.md §5](azure-service-guide.md)). Ghi là phương án B, chỉ dùng khi có quyết định data boundary bằng văn bản.

---

## 4. Luồng chi tiết một lượt hội thoại

```mermaid
sequenceDiagram
    autonumber
    participant U as Trình duyệt (VAD)
    participant API as FastAPI /voice (ACA)
    participant S as Speech STT
    participant G as S0b + guardrail
    participant L as Azure OpenAI
    participant T as Speech TTS v2

    U->>API: WSS mở phiên (token ngắn hạn)
    API->>S: Mở sẵn recognizer (continuous)
    API->>T: Mở sẵn synthesizer (pool)
    loop Người dùng đang nói
        U->>API: audio chunk 20–40 ms (chỉ khi VAD = speech)
        API->>S: push stream
        S-->>API: Recognizing (partial)
        API->>G: S0b quét partial (từ khóa khẩn cấp)
        API-->>U: caption partial
    end
    U->>API: VAD: end-of-speech
    S-->>API: Recognized (final)
    API->>G: S0b + check() + redact() trên câu final
    alt Khẩn cấp
        API-->>U: chuyển /urgent + audio cảnh báo đã cache (không gọi AI)
    else Câu trả lời catalogue
        API-->>U: audio đã tổng hợp sẵn (cache theo answer_id)
    else Cần LLM
        API->>L: chat.completions stream=true (đã redact)
        loop Token stream
            L-->>API: delta
            API->>API: gom đến hết câu, kiểm tra đầu ra
            API->>T: ghi câu vào TextStream
            T-->>API: audio chunk
            API-->>U: audio chunk (phát ngay)
        end
    end
    U->>API: Người dùng nói chen (barge-in)
    API->>T: dừng synthesis, xóa hàng đợi
```

### 4.1 Quy tắc an toàn khi stream, giữ đúng nguyên tắc "luật trước, AI sau"

| Quy tắc | Lý do |
|---|---|
| **S0b quét cả partial lẫn final.** Nếu trúng từ khóa khẩn cấp ở partial thì chuyển ngay sang trang `/urgent`, không chờ final. | Phát hiện khẩn cấp sớm hơn, và luôn chạy trước mọi lời gọi AI. |
| **Chỉ gọi LLM với câu final**, không gọi với partial. | Partial có thể sai. Không đoán trước nội dung sức khỏe. |
| `check()` và `redact()` của `chat/guardrail.py` chạy trên câu final trước khi gửi model. | Giữ nguyên tầng bảo vệ hiện có. |
| **Gate theo câu cho đầu ra:** gom token đến dấu câu (`.?!` hoặc dấu câu tiếng Ả Rập), kiểm tra câu, rồi mới đưa sang TTS. | Đã phát ra âm thanh thì không thu hồi được. Kiểm tra theo câu chỉ thêm khoảng 100–200 ms cho câu đầu tiên. |
| Với tác vụ có cấu trúc (`/chat/interpret` khớp câu trả lời catalogue), **không đọc văn bản của LLM**. Chỉ đọc câu catalogue đã duyệt, dùng âm thanh tổng hợp sẵn. | Đầu ra đã kiểm soát được và nhanh nhất (khoảng 500 ms). |
| Không lưu audio. Transcript chỉ nằm trong bộ nhớ của phiên. Telemetry chỉ ghi ms. | Giống quy tắc của `RF-35` cho `Server-Timing`. |

---

## 5. Các kỹ thuật giảm độ trễ và mức tác động

| # | Kỹ thuật | Cách làm | Tiết kiệm ước tính |
|---|---|---|---|
| 1 | STT streaming + partial | Đẩy audio liên tục bằng `PushAudioInputStream`. Hiển thị `Recognizing` | Bỏ được thời gian upload cả file và STT batch (1–2 s) |
| 2 | VAD phía client | Chỉ gửi audio khi có tiếng nói. Báo end-of-speech để chốt câu sớm | 300–800 ms chờ im lặng, và ít băng thông hơn |
| 3 | Ngưỡng im lặng ngắn ở Speech | `Speech_SegmentationSilenceTimeoutMs` khoảng 400–500 ms, hoặc phân đoạn `Semantic` (SDK ≥ 1.41, chỉ cho continuous recognition) | 300–700 ms so với mặc định |
| 4 | Azure OpenAI streaming | `stream=true`. Prompt ngắn. `max_tokens` thấp. Chỉ yêu cầu câu trả lời ngắn | Thời gian đến token đầu thay cho thời gian đến token cuối (1–3 s) |
| 5 | TTS input text streaming | `SpeechSynthesisRequestInputType.TextStream` trên endpoint WebSocket v2 | Không phải đợi đủ văn bản mới bắt đầu nói |
| 6 | Mở sẵn và tái sử dụng kết nối | `Connection.from_speech_synthesizer(...).open(True)`. Pool synthesizer. Một `OpenAI()` client dùng chung | Mỗi lần bỏ được bắt tay TCP + TLS + nâng cấp WebSocket (100–300 ms) |
| 7 | WebSocket client ↔ API | Một kết nối cho cả phiên, gửi audio hai chiều | Bỏ được bắt tay HTTP cho mỗi lượt |
| 8 | Cùng region | Speech, OpenAI, Container Apps, PostgreSQL ở cùng một region | Mỗi chặng trong nội bộ Azure từ hàng trăm ms xuống còn vài ms |
| 9 | Âm thanh nén | TTS xuất Opus hoặc WebM về trình duyệt | Ít băng thông hơn, nhất là trên di động |
| 10 | Cache âm thanh | Tổng hợp sẵn câu catalogue và câu cảnh báo khẩn cấp, lưu theo `answer_id` + giọng đọc | Bỏ hẳn chặng LLM và TTS (khoảng 500 ms) |
| 11 | Instance nóng | `minReplicas ≥ 1`. Đọc Key Vault một lần khi khởi động | Bỏ được cold start (theo `RF-35`: Key Vault + `create_all`) |

### 5.1 Ngân sách độ trễ cho một câu do LLM sinh ra (đích p50)

| Chặng | Ngân sách |
|---|---|
| Chờ im lặng cuối câu (VAD hoặc phân đoạn Speech) | 300–500 ms |
| STT trả final sau end-of-speech | 100–200 ms |
| S0b + guardrail | < 10 ms |
| Azure OpenAI, thời gian đến token đầu (cùng region, prompt ngắn) | 250–500 ms |
| Gom đủ câu đầu tiên (khoảng 8–15 token) | 100–200 ms |
| TTS byte đầu tiên (kết nối đã mở sẵn) | 100–200 ms |
| Mạng từ người dùng đến region, chiều về | 20–80 ms |
| **Tổng, tính từ lúc hết câu** | **≈ 0.9–1.7 s**. Mục tiêu p50 ≤ 1.0 s cần tối ưu tốt nhất ở từng chặng |

Các số trên là ước tính để lập kế hoạch. Phải đo lại sau khi triển khai (mục 8).

---

## 6. Phác thảo code (Python, FastAPI)

### 6.1 STT: partial results và ngưỡng im lặng ngắn

```python
import azure.cognitiveservices.speech as speechsdk

speech_config = speechsdk.SpeechConfig(endpoint=SPEECH_ENDPOINT)  # token Entra ID / managed identity
speech_config.speech_recognition_language = "ar-AE"  # hoặc "en-US"; xem §9 về tiếng Ả Rập
speech_config.set_property(speechsdk.PropertyId.Speech_SegmentationSilenceTimeoutMs, "450")
# Phương án khác: phân đoạn theo ngữ nghĩa (SDK >= 1.41, chỉ dùng cho continuous recognition)
# speech_config.set_property(speechsdk.PropertyId.Speech_SegmentationStrategy, "Semantic")

push = speechsdk.audio.PushAudioInputStream(
    speechsdk.audio.AudioStreamFormat(samples_per_second=16000, bits_per_sample=16, channels=1))
recognizer = speechsdk.SpeechRecognizer(speech_config, audio_config=speechsdk.audio.AudioConfig(stream=push))

recognizer.recognizing.connect(lambda e: on_partial(e.result.text))   # caption + quét S0b
recognizer.recognized.connect(lambda e: on_final(e.result.text))      # S0b + guardrail -> LLM
recognizer.start_continuous_recognition_async()
# Với mỗi khung audio nhận qua WebSocket: push.write(chunk)
```

### 6.2 LLM streaming và gate theo câu

```python
from openai import OpenAI
import re

client = OpenAI(base_url=f"https://{AOAI_RESOURCE}.openai.azure.com/openai/v1/",
                api_key=token_provider)  # tạo một lần, dùng chung (giữ kết nối)
SENTENCE_END = re.compile(r"[.!?؟]\s")

def stream_sentences(messages):
    buf = ""
    for chunk in client.chat.completions.create(model=DEPLOYMENT, messages=messages,
                                                stream=True, max_tokens=160):
        if not chunk.choices:
            continue
        buf += chunk.choices[0].delta.content or ""
        while (m := SENTENCE_END.search(buf)):
            sentence, buf = buf[: m.end()], buf[m.end():]
            if output_gate(sentence):          # kiểm tra đầu ra theo câu (không lộ PII, không đưa chẩn đoán)
                yield sentence
            else:
                yield SAFE_FALLBACK_SENTENCE   # câu an toàn đã duyệt, rồi dừng
                return
    if buf.strip() and output_gate(buf):
        yield buf
```

### 6.3 TTS input text streaming (WebSocket v2)

```python
tts_config = speechsdk.SpeechConfig(
    endpoint=f"wss://{REGION}.tts.speech.microsoft.com/cognitiveservices/websocket/v2")  # bắt buộc v2
tts_config.speech_synthesis_voice_name = VOICE  # giọng neural; không dùng SSML hay giọng OpenAI TTS
tts_config.set_speech_synthesis_output_format(
    speechsdk.SpeechSynthesisOutputFormat.Webm24Khz16BitMonoOpus)

synth = speechsdk.SpeechSynthesizer(speech_config=tts_config, audio_config=None)
speechsdk.Connection.from_speech_synthesizer(synth).open(True)  # mở sẵn khi bắt đầu phiên
synth.synthesizing.connect(lambda e: send_audio_to_ws(e.result.audio_data))

request = speechsdk.SpeechSynthesisRequest(
    input_type=speechsdk.SpeechSynthesisRequestInputType.TextStream)
task = synth.speak_async(request)
for sentence in stream_sentences(messages):
    request.input_stream.write(sentence)
request.input_stream.close()
task.get()
```

> Lưu ý: đã có người báo trên Microsoft Q&A rằng dùng input text streaming của Speech SDK Python trong FastAPI làm treo event loop. Nên chạy synthesizer trong thread riêng (`run_in_executor` hoặc một worker thread cho mỗi phiên) và đẩy audio về event loop qua `asyncio.Queue`.

### 6.4 WebSocket endpoint

```python
@app.websocket("/voice")
async def voice(ws: WebSocket):
    await ws.accept()                       # xác thực bằng token ngắn hạn trong query hoặc subprotocol
    session = VoiceSession(ws)              # mở sẵn recognizer + synthesizer, ghi mốc thời gian
    try:
        async for msg in ws.iter_bytes():   # audio PCM 16 kHz, chỉ khi VAD = speech
            session.push_audio(msg)
    finally:
        session.close()                     # dừng recognizer, trả synthesizer về pool, không lưu audio
```

---

## 7. Hạ tầng Azure

| Việc | Cấu hình |
|---|---|
| Resource group | Một RG, **mọi resource cùng một region**. Kiểm tra region của từng resource, không chỉ của RG |
| Speech | Resource AI Services hoặc Speech, Standard S0, custom subdomain (cần cho Entra ID). Tắt key nếu dùng managed identity |
| Azure OpenAI | Deployment loại **Standard (regional)**, không dùng Global hay Data Zone. Kiểm tra model có trong region không |
| Container Apps | Workload profile Consumption hoặc Dedicated. `minReplicas: 1`. Scale theo số kết nối đồng thời. Bật session affinity cho ingress. Có health probe |
| Front Door | Một route `/api/*` và `/voice` tới Container Apps, phần còn lại tới Static Web Apps. Bật WebSocket |
| Managed Identity | Container Apps → Key Vault (`Key Vault Secrets User`), → Speech (`Cognitive Services Speech User`), → OpenAI (`Cognitive Services OpenAI User`) |
| PostgreSQL | Flexible Server cùng region. Private endpoint hoặc firewall chỉ mở cho Container Apps |
| Application Insights | Workspace-based, endpoint ingestion theo region. **Không** ghi request body, transcript hay audio |
| IaC | Bicep hoặc `azd`. Một môi trường `demo` |

**Chọn region:** mặc định **UAE North**, theo [azure-service-guide.md §5](azure-service-guide.md). Trước khi chốt phải xác minh trong subscription:
1. Speech real-time STT, neural TTS và giọng đọc cần dùng có ở `uaenorth` không.
2. Model Azure OpenAI dự kiến dùng có deployment Standard ở `uaenorth` không.
3. Container Apps và PostgreSQL có quota ở đó không.

Nếu một dịch vụ không có ở UAE North, **dừng lại** và xin quyết định data boundary bằng văn bản. Không được tự chuyển sang region khác. Khi đã có quyết định, chuyển **toàn bộ** sang region đó để vẫn giữ được nguyên tắc cùng region.

---

## 8. Đo và nghiệm thu

Mở rộng `Server-Timing` của `RF-35` thành các mốc thời gian cho từng phiên WebSocket. Mỗi lượt hội thoại gửi một sự kiện `timing` về client và Application Insights, **chỉ chứa ms**:

| Mốc | Ý nghĩa |
|---|---|
| `t_first_partial` | Từ chunk audio đầu tiên đến partial đầu tiên |
| `t_eos` | Thời điểm VAD báo end-of-speech |
| `t_stt_final` | Từ `t_eos` đến `Recognized` |
| `t_llm_ttft` | Từ lúc gửi prompt đến token đầu tiên |
| `t_first_sentence` | Từ lúc gửi prompt đến lúc câu đầu tiên qua gate |
| `t_tts_first_byte` | `SpeechServiceResponse_SynthesisFirstByteLatencyMs` |
| `t_first_audio_played` | Đo ở client, từ `t_eos` đến lúc phát âm thanh đầu tiên (**chỉ số chính**) |

**Tiêu chí chấp nhận đề xuất:**

- [ ] **AC-36.1** Caption partial hiện lên ≤ 300 ms (p50) sau khi bắt đầu nói.
- [ ] **AC-36.2** `t_first_audio_played` ≤ 1.0 s (p50) và ≤ 1.5 s (p95) với câu do LLM sinh ra, đo trên 50 lượt synthetic.
- [ ] **AC-36.3** Câu trả lời catalogue và câu cảnh báo khẩn cấp (âm thanh đã cache) có `t_first_audio_played` ≤ 600 ms (p50).
- [ ] **AC-36.4** Từ khóa khẩn cấp trong partial chuyển sang `/urgent` trước khi có final, và không có lời gọi model nào.
- [ ] **AC-36.5** Không có câu nào được phát ra mà chưa qua gate đầu ra. Test bằng một model giả trả câu vi phạm.
- [ ] **AC-36.6** Barge-in dừng phát âm thanh trong ≤ 200 ms.
- [ ] **AC-36.7** Mọi resource nằm cùng một region. Có ảnh chụp danh sách resource kèm region.
- [ ] **AC-36.8** Logs và Application Insights không chứa transcript, audio hay PII. Test bằng cách tìm chuỗi đánh dấu trong log.

---

## 9. Rủi ro và quyết định còn mở

| Rủi ro hoặc câu hỏi | Ảnh hưởng | Hướng xử lý |
|---|---|---|
| `chat/guardrail.py::check()` hiện **từ chối mọi văn bản không phải ASCII** | Không xử lý được câu nói tiếng Ả Rập | Cần quyết định sản phẩm và lâm sàng: mở rộng guardrail cho tiếng Ả Rập (redact theo script Ả Rập), hoặc bản voice demo chỉ dùng tiếng Anh |
| Dịch vụ hoặc model có thể không có ở UAE North | Không giữ được nguyên tắc cùng region | Xác minh trước (§7). Nếu không có thì xin quyết định data boundary |
| Content filter của Azure OpenAI thêm độ trễ khi stream | Thời gian đến token đầu tăng | Giữ chế độ lọc mặc định (không bật lọc bất đồng bộ) vì đây là miền sức khỏe. Bù lại bằng cache và câu catalogue |
| Input text streaming không hỗ trợ SSML hay giọng OpenAI TTS | Hạn chế giọng và ngữ điệu | Chọn giọng neural có hỗ trợ ngôn ngữ cần dùng. Kiểm tra bảng ngôn ngữ |
| Lỗi event loop của Speech SDK Python khi dùng input streaming | Treo server | Chạy synthesizer trong thread riêng (§6.3). Load test trước khi demo |
| Partial STT sai dẫn tới báo động khẩn cấp nhầm | Chuyển `/urgent` nhầm | Chấp nhận được, vì an toàn là ưu tiên. Ghi lại tỷ lệ nhầm trong test synthetic |
| Chi phí Speech tính theo giờ audio. Instance luôn bật | Chi phí cố định cao hơn Vercel | Chỉ gửi audio khi VAD báo có tiếng nói. Giới hạn thời lượng phiên. Ngoài giờ demo đặt `minReplicas: 0` |

---

## 10. Kế hoạch triển khai

| Bước | Việc | Kết quả |
|---|---|---|
| 1 | Xác minh region và quota (§7) | Biên bản chọn region |
| 2 | Hạ tầng: Bicep hoặc `azd` cho Container Apps, Front Door, Speech, OpenAI, PostgreSQL, Key Vault, Application Insights | Môi trường `demo` |
| 3 | Chuyển API sang Container Apps, chuyển dữ liệu demo sang PostgreSQL Flexible Server | Gỡ được Vercel và Supabase |
| 4 | Thêm `stream()` vào `model_adapter/port.py` và `azure_openai.py`. `DisabledAdapter` trả câu catalogue | Adapter hỗ trợ streaming |
| 5 | Viết `VoiceSession`: STT, S0b, guardrail, LLM, gate theo câu, TTS, cùng endpoint `/voice` | Luồng thoại chạy được |
| 6 | Client: VAD, gửi audio qua WebSocket, phát audio streaming, barge-in | UI voice |
| 7 | Cache âm thanh cho câu catalogue và câu cảnh báo khẩn cấp | Đạt AC-36.3 |
| 8 | Đo theo §8. Tinh chỉnh ngưỡng im lặng, `max_tokens`, giọng đọc | Báo cáo độ trễ p50/p95 |

---

## 11. Nguồn tham khảo

Tài liệu Microsoft được kiểm tra ngày 2026-12-14. Danh sách region và tính năng có thể thay đổi, nên xác minh lại trong subscription.

- [Lower speech synthesis latency using Speech SDK](https://learn.microsoft.com/azure/ai-services/speech-service/how-to-lower-speech-synthesis-latency): mở sẵn kết nối, streaming, input text streaming với WebSocket v2, các chỉ số latency.
- [How to recognize speech](https://learn.microsoft.com/azure/ai-services/speech-service/how-to-recognize-speech): continuous recognition, phân đoạn ngữ nghĩa.
- [PropertyId (Speech SDK)](https://learn.microsoft.com/dotnet/api/microsoft.cognitiveservices.speech.propertyid): `Speech_SegmentationSilenceTimeoutMs`.
- [Azure OpenAI performance and latency](https://learn.microsoft.com/azure/ai-foundry/openai/how-to/latency): streaming, TTFT, các chỉ số trên Azure Monitor.
- [Speech service regions](https://learn.microsoft.com/azure/ai-services/speech-service/regions): khu vực xử lý dữ liệu, ngoại lệ của Voice Live.
- [Voice Live API overview](https://learn.microsoft.com/azure/ai-services/speech-service/voice-live): phương án B.
- [Microsoft Q&A: Python SDK input text streaming và event loop của FastAPI](https://learn.microsoft.com/en-us/answers/questions/5850986/it-seems-that-there-is-a-gc-bug-in-the-azure-speec)
