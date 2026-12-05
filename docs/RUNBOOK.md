# دليل التشغيل والبناء واستكشاف الأخطاء (RUNBOOK) — DataGuard Excel V1

تغطي هذه الوثيقة جميع أوضاع تشغيل وبناء وفحص **DataGuard Excel** (الإصدار `0.1.0`):
1. تشغيل الحزمة الجاهزة للمستخدم النهائي على Windows (بدون إنترنت أو تثبيت).
2. التشغيل المحلي للمطورين ومسؤولي الأنظمة (Windows / Linux / macOS).
3. بناء حزمة الإطلاق المستقلة والتحقق منها آلياً.
4. استكشاف الأخطاء الشائعة وحلها.

---

## 1. تشغيل الحزمة الجاهزة على Windows (وضع الإنتاج بدون إنترنت)

### المتطلبات
- نظام **Windows 10 / Windows 11 (64-bit)**.
- متصفح حديث مثبت على الجهاز (Microsoft Edge أو Chrome أو Firefox).
- **لا يلزم** اتصال بالإنترنت، ولا تثبيت Python أو Node.js، ولا صلاحيات مدير النظام (Administrator).

### خطوات التشغيل
1. فك ضغط الملف `DataGuardExcel-0.1.0-win-x64.zip` إلى أي مجلد محلي (مثلاً `C:\Apps\DataGuardExcel` أو مجلد يحتوي اسماً عربياً ومسافات).
2. شغّل **`DataGuardExcel\DataGuardExcel.exe`**.
3. عند أول تشغيل لنسخة غير موقّعة بشهادة Authenticode قد يعرض Windows SmartScreen نافذة تنبيه:
   - اضغط **«مزيد من المعلومات» (More info)** ثم **«تشغيل على أي حال» (Run anyway)**.
4. يبدأ الخادم المحلي على العنوان المحصور `127.0.0.1` بمنفذ حر تلقائي، ويفتح المتصفح الافتراضي عبر رابط دخول لمرة واحدة (`/auth/bootstrap?otp=...`).

### مواقع البيانات والترقية الآمنة
| المجلد | المسار على Windows | الملاحظات |
|---|---|---|
| مجلد البرنامج | المسار الذي فككت الضغط فيه | للقراءة فقط أثناء التشغيل؛ لا تُحفظ فيه أي بيانات مستخدم |
| مجلد البيانات ومساحات العمل | `%LOCALAPPDATA%\DataGuardExcel\data` | يضم قواعد بيانات SQLite، الملفات الأصلية المحمية (Vault)، والإصدارات المحفوظة |
| مجلد التصدير الافتراضي | `%USERPROFILE%\Documents\DataGuardExcel Exports` | يمكن تغييره من تبويب «التصدير» في الواجهة |

- **الترقية لإصدار أحدث:** أوقف البرنامج أولاً، ثم احذف مجلد البرنامج القديم واستبدله بالمجلد الجديد؛ ستبقى جميع مساحات العمل والملفات والسجلات محفوظة في `%LOCALAPPDATA%\DataGuardExcel\data` وتُرقّى مخططات SQLite تلقائياً عند التشغيل.
- **الإيقاف الآمن:** من داخل التطبيق عبر **«حالة النظام ← إيقاف الخادم»**، أو بإغلاق نافذة الطرفية السوداء.

---

## 2. إعداد بيئة التطوير والتشغيل المحلي من المصدر

### المتطلبات الأساسية للبناء والتطوير
- **Python 3.13**
- **Node.js 24 LTS** (`.nvmrc`) + `npm`
- **uv 0.13.x** لإدارة الحزم المقفلة بالبصمات (`--require-hashes`)

### الإعداد لأول مرة

**على Windows (PowerShell):**
```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1
```

**على Linux / macOS:**
```bash
cd backend && uv venv --python 3.13 .venv
VIRTUAL_ENV=.venv uv pip install --require-hashes -r requirements-dev.lock
VIRTUAL_ENV=.venv uv pip install --no-deps -e . && cd ..
npm ci
```

### أوضاع التشغيل من المصدر

| الوضع | الأمر (Windows) | الأمر (Linux / macOS) | الوصف |
|---|---|---|---|
| التطوير الحي (Hot Reload) | `scripts\windows\dev.ps1` | `scripts/dev.sh` | يشغّل الخادم الخلفي + Vite على `http://127.0.0.1:5173` |
| الخادم المحلي المدمج (يحاكي `.exe`) | `npm run build; backend\.venv\Scripts\python.exe -m app` | `npm run build && backend/.venv/bin/python -m app` | يخدم الواجهة المبنية ويفتح المتصفح برابط OTP لمرة واحدة |
| خادم بدون فتح متصفح تلقائي | `backend\.venv\Scripts\python.exe -m app --no-browser --port 8765` | `backend/.venv/bin/python -m app --no-browser --port 8765` | يطبع رابط الدخول لمرة واحدة في الطرفية |

### متغيرات البيئة الاختيارية (`DG_*`)
- `DG_PORT`: تثبيت رقم المنفذ المحلي بدلاً من اختيار منفذ حر تلقائياً (الخادم يرفض دائماً أي عنوان غير `127.0.0.1`).
- `DG_DATA_DIR`: تحديد مسار بديل لمجلد البيانات.
- `DG_WEB_DIST_DIR`: مسار مجلد الواجهة المبنية (`apps/web/dist`) عند التشغيل من المصدر.

---

## 3. بناء الحزمة المستقلة وفحصها (Packaging & Smoke)

### على Windows (الإصدار المعتمد للتسليم)
```powershell
# 1. بناء مجلد DataGuardExcel\ والأرشيف الموضب + بصمة SHA-256 + فحص Windows Defender
powershell -ExecutionPolicy Bypass -File scripts\windows\build_package.ps1

# (اختياري) البناء مع توقيع رقمي Authenticode من مخزن شهادات المستخدم:
powershell -ExecutionPolicy Bypass -File scripts\windows\build_package.ps1 -CertThumbprint <SHA1>

# 2. اختبار الدخان المعزول شبكياً ومسار عربي بمسافات (يتطلب صلاحية مسؤول لقاعدة جدار الحماية المؤقتة)
powershell -ExecutionPolicy Bypass -File scripts\windows\smoke_package.ps1
```
ينتج في مجلد `release\`:
- `DataGuardExcel\` (يضم `DataGuardExcel.exe` + `_internal\` + `README.txt` + `USER_GUIDE_AR.md` + `KNOWN_LIMITATIONS.md` + `THIRD_PARTY_LICENSES.md`)
- `DataGuardExcel-0.1.0-win-x64.zip` وملف البصمة `.sha256`
- `build-info.json`

### على Linux (للتحقق المماثل في بيئة التكامل المستمر)
```bash
scripts/build_package.sh release
backend/.venv/bin/python scripts/gen_fixtures.py ~/.cache/e2e-fx
unshare -rn sh -c 'ip link set lo up; backend/.venv/bin/python scripts/package_smoke.py \
  --package release/DataGuardExcel --fixtures ~/.cache/e2e-fx --work /tmp/dg-smoke'
DG_BIN=release/DataGuardExcel/DataGuardExcel scripts/e2e/run.sh phase10
```

---

## 4. بوابات الجودة والاختبارات (CI Gates)

```bash
# الخلفية: التنسيق، التحقق الساكن، حدود المعمارية، والاختبارات الشاملة مع التغطية
cd backend
.venv/bin/ruff check app tests ../scripts
.venv/bin/ruff format --check app tests ../scripts
.venv/bin/mypy --config-file pyproject.toml
.venv/bin/lint-imports --no-cache
.venv/bin/python -m pytest --cov=app
cd ..

# عقد الواجهة البرمجية (OpenAPI <-> TypeScript SDK)
backend/.venv/bin/python scripts/export_openapi.py --check
npm run contracts:gen && git diff --exit-code apps/web/src/api/generated

# الواجهة الأمامية: التنسيق، التدقيق، الأنواع، اختبارات الوحدات، والبناء الخالي من الروابط الخارجية
npm run format:check -w apps/web
npm run lint && npm run typecheck && npm run test && npm run build
backend/.venv/bin/python scripts/check_offline_dist.py apps/web/dist

# بوابة التراخيص وتوليد ملفات فحص Excel اليدوي (EV-01..05)
backend/.venv/bin/python scripts/check_licenses.py --report docs/reports/licenses_runtime.md
cd backend && .venv/bin/python ../scripts/make_ev_files.py ../fixtures-out/ev && cd ..
```

---

## 5. استكشاف الأخطاء الشائعة وحلها (Troubleshooting)

| المشكلة / الرسالة | السبب | الحل |
|---|---|---|
| **«رابط الدخول استُخدم مسبقاً أو منتهي الصلاحية»** عند تحديث صفحة `/auth/bootstrap` | رمز الدخول (`otp`) صالح للاستخدام مرة واحدة فقط لأسباب أمنية | إذا كان المتصفح قد سجّل الدخول بالفعل، افتح الصفحة الرئيسية `http://127.0.0.1:<port>/` مباشرة، أو شغّل `DataGuardExcel.exe` مرة أخرى ليصدر رابط دخول جديداً للنسخة العاملة |
| **البرنامج يغلق فوراً عند تشغيله مرة ثانية** | آلية النسخة الواحدة (`Single-Instance`) اكتشفت أن الخادم يعمل بالفعل | هذا سلوك مقصود؛ سيفتح المتصفح تلقائياً على النسخة العاملة الحالية |
| **تعذّر بدء الخادم بعد إيقاف قسري أو انقطاع كهرباء** | بقاء ملف قفل قديم أو مهام متقطعة | يتحقق المشغّل تلقائياً من حيوية العملية ويتجاوز `instance.json` القديم، كما يوسم أي مهام متقطعة بـ `INTERRUPTED` وينظف الملفات المؤقتة تلقائياً عند فتح المساحة |
| **رفض استيراد مصنف برسالة `ENCRYPTED_WORKBOOK`** | المصنف محمي بكلمة مرور فتح (تشفير كامل للملف) | افتح المصنف في Excel، أحفظ نسخة غير مشفرة بكلمة مرور فتح، ثم استوردها |
| **رسالة `PRESERVATION_RISK_BLOCKED` عند محاولة تعديل خلية** | الخلية هي الخلية الرئيسية لصيغة مشتركة (`SHARED_FORMULA_MASTER`) أو داخل صيغة مصفوفة (`ARRAY_FORMULA`) | حماية مقصودة لمنع إتلاف الصيغ في المصنف الناتج؛ عدّل مدخلات الصيغة بدلاً من الكتابة فوق خلية المعادلة الرئيسية |
| **تحذير عند تصدير ملف `.xls` قديم** | صيغة BIFF8 الثنائية القديمة لا تدعم التعديل الجراحي المباشر | يصدّر النظام الملف بصيغة `.xlsx` حديثة بالقيم فقط مع التحقق من تطابق جميع القيم والأوراق |
