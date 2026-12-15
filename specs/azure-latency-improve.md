# Tối ưu độ trễ khi triển khai Sanad trên Azure Container Apps

**Cập nhật:** 2026-12-15  
**Trạng thái:** `PROPOSED` / `TECH_TBD`. Tài liệu rà soát từ source code hiện tại cho mô hình triển khai **thuần Azure Container Apps** (tham chiếu [azure-container.md](azure-container.md), [azure-key-vault.md](azure-key-vault.md) và [RUNBOOK.md](../RUNBOOK.md#deploy-to-azure-container-apps-manual)).  
**Phạm vi:** Dành cho bản thử nghiệm dùng dữ liệu tổng hợp (`synthetic data only`). Không thay đổi quy tắc lâm sàng (`CLINICAL_TBD`), không bỏ qua bước kiểm tra khẩn cấp hay cổng phê duyệt.

---

## 1. Kiến trúc triển khai trên Azure Container Apps (theo source code)

```mermaid
flowchart LR
    Browser["Trình duyệt (apps/web)<br/>React + Vite + sw.js<br/>React.lazy cho ClinicianPortal & MockFacilityPortal"]
    Web["sanad-web (Azure Container App · External HTTPS)<br/>nginx:1.27-alpine · 1–2 replicas · UAE North<br/>Phục vụ dist/, sw.js, urgent.html"]
    Router["Container Apps Internal Router<br/>HTTP/1.1 · Host: sanad-api"]
    MW["RequestContextMiddleware (middleware.py)<br/>Security Headers, Cache-Control: no-store,<br/>X-Request-ID & Server-Timing"]
    API["sanad-api (Azure Container App · Internal :8000)<br/>FastAPI + Uvicorn · 1 replica · UAE North<br/>State Machine, Consent, Gatekeeper, evaluate_gate"]
    DB[("SQLite /tmp/sanad.db (mặc định)<br/>hoặc Azure PostgreSQL (UAE North)")]
    KV[("Azure Key Vault (sanad-demo-kv3108)<br/>keyvaultref + Managed Identity<br/>Nạp env var khi container khởi động")]
    AI["Azure OpenAI (tùy chọn, mặc định tắt)<br/>gpt-6-luna · S0b + guardrail trước khi gọi"]

    Browser -->|"HTTPS (static + /api/*)"| Web
    Web -->|"HTTP/1.1 /api/*, /version"| Router --> MW --> API
    KV -.->|"keyvaultref (0 ms trên request path)"| API
    API --> DB
    API -.->|"Chỉ /chat/interpret & /report/explanation"| AI
```

### Luồng an toàn khẩn cấp (không phụ thuộc mạng hoặc model)

```mermaid
flowchart TD
    Input["Nhập liệu bệnh nhân (/safety hoặc /chat/interpret)"]
    S0["SafetyScreen.tsx + rules/emergency.draft-0.1.json<br/>Kiểm tra ngay trên trình duyệt nếu mất mạng"]
    S0b["emergency_text.py: scan_text (S0b)<br/>Chạy deterministically trên sanad-api"]
    IG["chat/guardrail.py<br/>decode() → check() → redact()"]
    Model["AzureOpenAIAdapter / DisabledAdapter<br/>timeout 12s, tối đa 2 lần thử"]
    Urgent["/urgent.html (precached bởi sw.js)"]

    Input --> S0
    S0 -->|"Có dấu hiệu khẩn cấp"| Urgent
    S0 -->|"An toàn / Gõ chat"| S0b
    S0b -->|"Trúng từ khóa khẩn cấp (không gọi AI)"| Urgent
    S0b -->|"Sạch"| IG
    IG -->|"Chứa PII/SĐT/Email/ngoài ASCII"| Reject["NEEDS_CORRECTION (chặn trước model)"]
    IG -->|"Hợp lệ (đã redact)"| Model
```

---

## 2. Điểm mạnh sẵn có khi chạy thuần Azure Container Apps

So với serverless (Vercel), mô hình `sanad-web` + `sanad-api` trên **Azure Container Apps (`uaenorth`)** đã tự loại bỏ nhiều nguồn trễ lớn:

1. **Không tốn độ trễ gọi Key Vault trên từng request:** Theo [azure-key-vault.md](azure-key-vault.md), Container Apps nạp `reviewer-pw`, `facility-pw` từ `sanad-demo-kv3108` qua `keyvaultref` + Managed Identity thành biến môi trường lúc khởi động container → độ trễ Key Vault trong request bằng `0 ms`.
2. **Không cold start khi giữ `--min-replicas 1`:** Cả `sanad-web` (1–2 replicas) và `sanad-api` (cố định 1 replica) đều luôn ấm, không phải import lại FastAPI/SQLAlchemy hay load lại `rules/` và `catalogue/` mỗi request.
3. **Database nội bộ cực nhanh (khi dùng SQLite):** `SANAD_DATABASE_URL=sqlite:////tmp/sanad.db` nằm ngay trong container `sanad-api` → độ trễ truy vấn `< 1 ms`, không có round-trip mạng (đổi lại mất dữ liệu tổng hợp khi restart/redeploy).
4. **Đồng vị trí vùng địa lý (UAE North):** Đặt `sanad-env`, ACR `sanaddemo`, Key Vault `sanad-demo-kv3108` và Azure OpenAI cùng vùng `uaenorth` giúp giảm tối đa độ trễ mạng nội bộ và chuẩn bị sẵn cho yêu cầu cư trú dữ liệu UAE nếu pilot sau này.

---

## 3. Các cải tiến độ trễ đã có sẵn trong source code

| Hạng mục | File trong source code | Tác dụng thực tế trên Azure Container Apps |
|---|---|---|
| **Đo độ trễ từng chặng (`Server-Timing`)** | [apps/api/sanad_api/middleware.py](../apps/api/sanad_api/middleware.py) | Mọi response API trả về header `Server-Timing` (`cold`, `kv`, `db`, `model`, `total` theo ms, không ghi dữ liệu sức khỏe) để đo p50/p95 trực tiếp trên hosted URL. |
| **Tách bundle nhân viên bằng `React.lazy`** | [apps/web/src/App.tsx](../apps/web/src/App.tsx) | `ClinicianPortal` (~25 KB) và `MockFacilityPortal` (~12 KB) chỉ tải khi mở tab nhân viên; giảm bundle chính của bệnh nhân từ ~496 KB xuống ~463 KB (~126 KB gzip). |
| **Gọi song song trên màn hình theo dõi** | [apps/web/src/pages/TrackingScreen.tsx](../apps/web/src/pages/TrackingScreen.tsx) | Hàm `refresh()` gọi `Promise.all([api.getTracking(caseId), api.getCaseState(caseId)])` thay vì chờ tuần tự 2 round-trip. |
| **Proxy HTTP/1.1 & tắt access log** | [apps/web/nginx/default.conf.template](../apps/web/nginx/default.conf.template) | `proxy_http_version 1.1` tránh lỗi 426 từ Container Apps router; `access_log off` giảm I/O đĩa và giữ log mỏng (Invariant 10). |
| **Tách migration khi chuyển sang PostgreSQL** | [apps/api/sanad_api/migrate.py](../apps/api/sanad_api/migrate.py), [main.py](../apps/api/sanad_api/main.py) | Hỗ trợ `SANAD_SCHEMA_INIT=skip` + `python -m sanad_api.migrate` để không chạy `create_all` khi khởi động container nếu dùng Azure PostgreSQL. |
| **Lazy import các thư viện nặng** | [apps/api/sanad_api/model_adapter/factory.py](../apps/api/sanad_api/model_adapter/factory.py), [document_import/routes.py](../apps/api/sanad_api/document_import/routes.py) | `openai`, `langfuse`, `rapidocr` chỉ import khi bật tính năng tương ứng, giúp container khởi động nhanh. |

---

## 4. Điểm nghẽn còn lại trên Azure Container Apps & cách tối ưu tiếp

Rà soát trực tiếp [apps/web/nginx/default.conf.template](../apps/web/nginx/default.conf.template), [apps/api/sanad_api/db.py](../apps/api/sanad_api/db.py) và [azure-container.md](azure-container.md), còn **5 điểm** có thể cải thiện rõ rệt độ trễ:

| Ưu tiên | Điểm nghẽn trong source code hiện tại | Cách khắc phục đề xuất | Lợi ích kỳ vọng |
|---|---|---|---|
| **P0** | **nginx chưa bật `gzip` và chưa cache dài hạn `/assets/`** (`default.conf.template` dòng 48–50 chỉ có `try_files $uri =404;`) | Bật `gzip on; gzip_types text/plain text/css application/javascript application/json image/svg+xml;` và thêm `add_header Cache-Control "public, max-age=31536000, immutable";` cho `location /assets/` (giữ nguyên `no-cache` cho `/index.html`, `/sw.js` và `no-store` cho `/api/`). | Giảm ~73% dung lượng tải JS/CSS lần đầu (~463 KB → ~126 KB) và loại bỏ tải lại asset ở các lần mở sau. |
| **P0** | **nginx mở kết nối TCP mới tới `sanad-api` mỗi request** | Thêm `proxy_set_header Connection "";` (cùng `upstream` keepalive khi `API_HOST` cố định) trong block `location ~ ^/(api/\|version$)`. | Giảm độ trễ bắt tay TCP nội bộ giữa `sanad-web` và `sanad-api`. |
| **P1** | **Chưa cấu hình health/readiness probe trên Container Apps** (`azure-container.md §1`) | Thêm readiness & startup probe gọi `GET /version` trên `sanad-api` (port 8000) và `GET /urgent.html` trên `sanad-web` (port 80). | Tránh request rơi vào container chưa khởi động xong khi rollout bản mới. |
| **P1** | **SQLite khóa đọc khi có ghi (`db.py`)** | Trong `db.py` `_on_connect`, cân nhắc bật `PRAGMA journal_mode=WAL;` và `PRAGMA synchronous=NORMAL;` cho SQLite `/tmp/sanad.db` (giữ nguyên `PRAGMA foreign_keys=ON` và `BEGIN IMMEDIATE` để không phá AC-12.3). | Giảm tranh chấp đọc/ghi khi nhiều tab demo (Patient + Reviewer + Facility) chạy đồng thời. |
| **P2** | **Độ trễ gọi Azure OpenAI (2–4s) khi gõ chat** | Đảm bảo deployment `gpt-6-luna` nằm cùng vùng `uaenorth`, giữ `SANAD_MODEL_MAX_COMPLETION_TOKENS` nhỏ (mặc định `800`, có thể thử `256` cho `intake.extract.v1` sau khi đo đánh giá `RF-23`), và giữ nguyên fallback sang nút bấm khi timeout. | Giảm thời gian phản hồi chat AI mà không ảnh hưởng luồng khẩn cấp hay các API không dùng AI. |

---

## 5. Cách đo và kiểm chứng độ trễ trên Azure Container Apps

1. **Lấy URL của `sanad-web`:**
   ```bash
   WEB=$(az containerapp show -g sanad-demo-rg -n sanad-web --query properties.configuration.ingress.fqdn -o tsv)
   ```
2. **Kiểm tra `Server-Timing` và nén phản hồi:**
   ```bash
   # Độ trễ nội bộ từng chặng từ API
   curl -sI "https://$WEB/version" | grep -i -E "HTTP/|server-timing|cache-control"

   # Đo tổng thời gian kết nối + TLS + TTFB từ máy của bạn
   curl -o /dev/null -s -w "dns=%{time_namelookup}s tcp=%{time_connect}s tls=%{time_appconnect}s ttfb=%{time_starttransfer}s total=%{time_total}s\n" \
     "https://$WEB/version"
   ```
3. **Kiểm tra tài nguyên đang ở cùng vùng `uaenorth`:**
   ```bash
   az containerapp env show -g sanad-demo-rg -n sanad-env --query location -o tsv
   az keyvault show -n sanad-demo-kv3108 --query location -o tsv
   ```
4. **Kiểm tra bảo mật sau khi deploy:**
   ```bash
   ./scripts/security-smoke.sh "https://$WEB"
   ```
