# Cải thiện độ trễ trên Vercel kết hợp dịch vụ Azure (`RF-35`)

**Ngày viết:** 2026-12-08  
**Trạng thái:** `PROPOSED` / Đã triển khai phần tối ưu trong source code (xem [Sanad_Improvement_Plan.md §5](Sanad_Improvement_Plan.md#5-latency-on-vercel-with-azure-services)).  
**Phạm vi:** Tài liệu này chỉ mô tả tối ưu hạ tầng và hiệu năng cho bản thử nghiệm dùng dữ liệu tổng hợp (`synthetic data only`), không thay đổi quy tắc lâm sàng (`CLINICAL_TBD`) và không thay thế yêu cầu cư trú dữ liệu nếu triển khai pilot thật tại UAE.

---

## 1. Kiến trúc luồng request thực tế (theo source code)

Sơ đồ dưới đây phản ánh đúng các thành phần đang chạy trong source code hiện tại:

```mermaid
flowchart LR
    Browser["Trình duyệt (apps/web)<br/>React + Vite + sw.js<br/>React.lazy cho ClinicianPortal & MockFacilityPortal"]
    CDN["Vercel Edge / CDN<br/>Static dist/ + Security Headers<br/>(Cache-Control: no-cache cho sw.js, index.html)"]
    Entry["api/index.py (Vercel Python, fluid: true)<br/>Cold start: ClientSecretCredential + ThreadPoolExecutor<br/>lấy song song 4 secrets từ Key Vault"]
    KV[("Azure Key Vault<br/>sanad-demo-kv3108")]
    MW["RequestContextMiddleware (middleware.py)<br/>Gắn X-Request-ID, Security Headers,<br/>Cache-Control: no-store & Server-Timing"]
    API["FastAPI (sanad_api/main.py)<br/>SANAD_SCHEMA_INIT=skip bỏ qua create_all<br/>RateLimiter + State Machine + Gate"]
    DB[("PostgreSQL (Supabase :6543)<br/>db.py: QueuePool(2+2, pre_ping)<br/>prepare_threshold=None")]
    AI["Azure OpenAI (tùy chọn, mặc định tắt)<br/>S0b + guardrail.check/redact trước khi gọi"]

    Browser -->|"Static assets"| CDN
    Browser -->|"/api/* & /version (same-origin)"| Entry
    Entry -.->|"Cold start 1 lần / instance"| KV
    Entry --> MW --> API
    API -->|"TCP/TLS pooled"| DB
    API -.->|"Chỉ /chat/interpret & /report/explanation"| AI
```

### Luồng kiểm tra khẩn cấp và dữ liệu tĩnh

```mermaid
flowchart TD
    UserInput["Nhập liệu bệnh nhân (/safety hoặc /chat/interpret)"]
    S0["SafetyScreen.tsx / rules/emergency.draft-0.1.json<br/>Kiểm tra ngay trên trình duyệt nếu mất mạng"]
    S0b["emergency_text.py: scan_text (S0b)<br/>Chạy deterministically trên server"]
    IG["chat/guardrail.py<br/>decode() → check() → redact()"]
    Model["AzureOpenAIAdapter / DisabledAdapter"]
    Urgent["/urgent.html (precached bởi sw.js)"]

    UserInput --> S0
    S0 -->|"Có dấu hiệu khẩn cấp"| Urgent
    S0 -->|"An toàn / Gõ chat"| S0b
    S0b -->|"Trúng từ khóa khẩn cấp (không gọi AI)"| Urgent
    S0b -->|"Sạch"| IG
    IG -->|"Chứa PII/SĐT/Email/Ngôn ngữ ngoài ASCII"| Reject["NEEDS_CORRECTION (chặn trước model)"]
    IG -->|"Hợp lệ (đã redact)"| Model
```

---

## 2. Các nguyên nhân gây độ trễ cao trước khi tối ưu

1. **Cold start gọi Azure Key Vault tuần tự:** Dùng `DefaultAzureCredential()` dò nhiều chuỗi xác thực trước khi lấy token, sau đó gọi `get_secret()` lần lượt 4 lần (`database-url`, `reviewer-pw`, `facility-pw`, `azure-openai-key`).
2. **Kiểm tra tạo bảng mỗi lần cold start:** `create_app()` mặc định gọi `Base.metadata.create_all(engine)` kiểm tra 19 bảng qua mạng tới PostgreSQL từ xa.
3. **Mở kết nối PostgreSQL mới trên mỗi request:** `db.py` trước đây dùng `NullPool` khi chạy trên `VERCEL`, khiến mỗi request API phải bắt tay TLS/TCP lại từ đầu tới Supabase Transaction Pooler (`6543`).
4. **Chưa có số đo độ trễ từng chặng (`Server-Timing`):** Không tách được thời gian nằm ở cold start, Key Vault, DB hay model.
5. **Bundle trang đầu nặng & gọi tuần tự ở màn hình theo dõi:** `ClinicianPortal` và `MockFacilityPortal` nằm chung trong bundle chính của bệnh nhân; `TrackingScreen.tsx` khi bấm Refresh gọi `getTracking` rồi mới gọi `getCaseState`.
6. **Khoảng cách địa lý (Region mismatch):** Vercel mặc định chạy tại `iad1` (US East), trong khi Supabase và Azure OpenAI đặt ở châu Á / Trung Đông.

---

## 3. Các cải tiến đã triển khai trong source code (`RF-35`)

| Mã AC | File thay đổi | Giải pháp đã cài đặt |
|---|---|---|
| **AC-35.1** | [apps/api/sanad_api/middleware.py](../apps/api/sanad_api/middleware.py), [api/index.py](../api/index.py) | Gắn header `Server-Timing` trên mọi response với 5 chỉ số chỉ gồm mili-giây (không chứa nội dung sức khỏe): `cold`, `kv`, `db`, `model`, `total`. |
| **AC-35.3** | [api/index.py](../api/index.py) | Khi có `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, dùng thẳng `ClientSecretCredential` (bỏ qua probe chain) và tải song song các secret còn thiếu bằng `ThreadPoolExecutor`, ghi lại tổng thời gian vào `kv_cold_ms`. |
| **AC-35.4** | [apps/api/sanad_api/config.py](../apps/api/sanad_api/config.py), [apps/api/sanad_api/main.py](../apps/api/sanad_api/main.py), [apps/api/sanad_api/migrate.py](../apps/api/sanad_api/migrate.py) | Thêm biến `SANAD_SCHEMA_INIT=skip` để `create_app()` bỏ qua `create_all` trên môi trường deploy; tách lệnh `python -m sanad_api.migrate` để chạy 1 lần lúc deploy. |
| **AC-35.5 / AC-35.6** | [apps/api/sanad_api/db.py](../apps/api/sanad_api/db.py), [vercel.json](../vercel.json) | Bật `"fluid": true` trong `vercel.json`. Trên Vercel, `make_engine()` dùng `QueuePool` gọn (`pool_size=2`, `max_overflow=2`, `pool_pre_ping=True`, `pool_recycle=300`, `prepare_threshold=None`) cho Supabase `:6543`; hỗ trợ `SANAD_DB_POOL=null` để quay về `NullPool` nếu cần. |
| **AC-35.8** | [apps/web/src/App.tsx](../apps/web/src/App.tsx) | Tách `ClinicianPortal` và `MockFacilityPortal` bằng `React.lazy` + `<Suspense>` để bệnh nhân không phải tải code của nhân viên ở lần mở trang đầu (giảm bundle chính từ ~496 KB xuống ~463 KB). |
| **AC-35.9** | [apps/web/src/pages/TrackingScreen.tsx](../apps/web/src/pages/TrackingScreen.tsx) | Đổi hàm `refresh()` sang `Promise.all([api.getTracking(caseId), api.getCaseState(caseId)])` để gọi song song. |

---

## 4. Việc cần cấu hình thêm khi vận hành trên Vercel (`AC-35.2`, `T6.18`–`T6.19`)

1. **Đặt region gần database & Azure (`AC-35.2`):**
   - Kiểm tra vị trí Supabase hiện tại (`ap-southeast-1` hoặc `ap-south-1`) và Azure OpenAI (`uaenorth`).
   - Thêm `"regions": ["sin1"]` (Singapore, gần `ap-southeast-1`) hoặc `"regions": ["bom1"]` (Mumbai, gần `ap-south-1` và `uaenorth`) vào [vercel.json](../vercel.json) tùy theo region của Supabase (gói Hobby cho phép chọn 1 region).
2. **Bật bỏ qua schema init trên Vercel Production (`AC-35.4`):**
   - Chạy migration 1 lần trước khi mở traffic:
     ```bash
     cd apps/api
     SANAD_DATABASE_URL="postgresql+psycopg://..." .venv/bin/python -m sanad_api.migrate
     ```
   - Đặt biến môi trường trên Vercel: `SANAD_SCHEMA_INIT=skip`.
3. **Chuyển secret sang Vercel Sensitive Env Vars (tùy chọn tối ưu thêm):**
   - Nếu không bắt buộc giữ Azure Key Vault cho môi trường Vercel, đặt trực tiếp 4 biến dạng **Sensitive** trên Vercel sẽ đưa `kv;dur` về `0.0 ms`. Nếu vẫn giữ Key Vault, `ClientSecretCredential` + `ThreadPoolExecutor` chỉ chạy 1 lần khi instance cold start.
4. **Đo kiểm chứng sau deploy (`AC-35.1`):**
   ```bash
   curl -i -s https://aetherhealth-sanad-front-door.vercel.app/version | grep -i server-timing
   ```
   Theo dõi `kv;dur`, `db;dur`, `model;dur` và `total;dur` cho luồng J1 ở cả trạng thái cold và warm.
