# تقرير التدقيق والإصلاح — مراجعة الأخطاء، التعارضات، والنقص في الميزات والتنسيق

**التاريخ:** 2026-12-01
**الالتزام:** `6a66bb7` على الفرع `main` (19 ملفًا، 635 إضافة، 286 حذفًا)
**المجالات المدروسة:** الواجهة الخلفية (تقارير المصنفات، لوحة التحكم، المطابقة)، الواجهة الأمامية (لوحة التحكم، إدارة المساحات، النوافذ المنبثقة، التنسيق)، الاختبارات، الترجمة، البناء والتوزيع.

---

## 1. الخلفية (Backend)

### 1.1 تعارض/نقص: مسار تصدير المطابقة غير منسق مع مسار التقارير الموحّد
- **المشكلة:** كان تصدير تقارير المطابقة يحتوي على نسخة مكررة من بناء XLSX (`_build_report_xlsx`) منفصلة عن `tabular_report.py`، ما يعني تطبيق منطق التعطيل (إبطال حقن الصيغ) والتنسيق بشكل غير متزامن وخطر التضارب بين المسارين.
- **الإصلاح:** تم إعادة تهيئة `use_cases/matching.py::run_report_export` لاستخدام `build_csv_bytes` و`build_xlsx_bytes` من `tabular_report.py`، وحذف التكرار. النتيجة: سلوك موحّد للحقن (إبطال `=`, `+`, `-`, `@`) وتنسيق OOXML واحد.
- **التحقق:** اختبارات `test_matching_api.py` و`test_dashboard_api.py` تمر.

### 1.2 نقص: تنسيق تقارير XLSX غير كافٍ (لا عمود مقاس، لا تثبيت صفوف، لا تصفية)
- **المشكلة:** المصنفات المُصدرة لم تكن تحتوي على تثبيت لصف العنوان، أو تصفية تلقائية، أو عرض أعمدة مناسب، أو حماية ضد القيم غير المحدودة (NaN).
- **الإصلاح (`tabular_report.py`):**
  - stylesheet ثلاثي المستويات RTL: رأس أزرق سافير (`FF0F4FB8`)، صفوف متقاطعة، حواف محددة.
  - أعمدة ذات عرض تلقائي محسوب من المحتوى (12–54).
  - تثبيت `freeze_panes = A2`، إضافة `<autoFilter>`.
  - فحص `math.isfinite` لمنع قيم NaN/Inf من كسر الملف.
- **التحقق:** اختبارات `test_tabular_report_neutralises_formula_injection_and_builds_valid_ooxml` تؤكد `freeze_panes`، `auto_filter.ref`، عرض العمود، وتخزين `"nan"` كسلسلة.

### 1.3 تعارض: لوحة التحكم ت aggregate فقط أحدث تشغيل لكل نوع — أدت إزالة التجميع المتعدد إلى بيانات غير متسقة
- **المشكلة:** `dashboard_store.py` كانت تأخذ أحدث تشغيل Validation/Cleaning/Matching فقط، فإذا كانت ملفات مختلفة لها تشغيلات منفصلة (مثلاً Validation لـ file1 و Validation لـ file2) كان أحدهما يُستبعد، وإزالة ملف لا تستبعد مشاكله.
- **الإصلاح:**
  - تجميع التشغيلات المتعددة لكل sheet نشط حسب الملف (`_active_quality_run_pairs`، `_active_matching_runs`).
  - استبعاد الملفات المحذوفة فورًا من مؤشرات KPIs.
  - تصدير `run_id` صريح عند حالة `SUPERSEDED` في تقارير لوحة التحكم.
  - تحويل `or_(not active_file_ids, ...)` إلى شرط SQL صريح (`true()`) لتفادي خطأ Mypy.
- **التحقق:** اختبار جديد `test_disjoint_per_file_runs_coexist_and_removed_files_are_excluded` يؤكد بقاء مشاكل file1 بعد تشغيل file2، واستبعاد file2 فور الحذف.

### 1.4 نقص: التقارير المصدرة من لوحة التحكم غير مترجمة للعربية (التسميات، الحالات، أنواع المجموعات)
- **المشكلة:** جداول التقارير كانت تستخدم رموزًا إنجليزية خام (`status`, `match_class`، `group_type`...).
- **الإصلاح (`use_cases/dashboard.py`):** خرائط تسميات عربية كاملة (`_CLEANING_LABELS_AR`, `_FILE_STATUS_AR`, `_STATUS_LABELS_AR`, `_GROUP_TYPE_AR`, `_MATCH_CLASS_AR`, `_AUDIT_RESULT_AR`, `_ROLLBACK_AR`) في جميع جداول التقارير المُصدرة.
- **التحقق:** `ruff`، `mypy`، `pytest` (608 ناجح) تمر.

## 2. الواجهة الأمامية (Frontend)

### 2.1 نقص: بيانات لوحة التحكم تصبح قديمة عند العودة إلى الصفحة
- **المشكلة:** `queryClient` العالمي يستخدم `staleTime: 10_000`، فبعد العودة إلى `DashboardPage` تُعرض مؤشرات KPIs قديمة رغم إجراء تعديلات أو تشغيلات.
- **الإصلاح (`useDashboard.ts`):** إضافة `staleTime: 0` و`refetchOnMount: 'always'` إلى `useWorkspaceDashboard`.

### 2.2 تعارض: زر فتح المحرر في لوحة التحكم غير متناسق مع صفحة الملفات
- **المشكلة:** `DashboardPage` كانت تُظهر دائمًا «فتح المحرر» حتى لملفات `.xls` (يجب أن تكون «عرض» لأنها للقراءة فقط)، وتعطيل الزر كان يعتمد على `status` فقط دون مراعاة `compatibility === 'blocked'`.
- **الإصلاح (`DashboardPage.tsx`):** 
  - الزر يعرض `t('files.list.view')` لملفات `.xls` و`t('files.list.edit')` لغيرها (تطابق مع `FilesPage.tsx`).
  - تعطيل الزر عند `compatibility === 'blocked'` بالإضافة إلى فحص الوضع.
- **التحقق:** اختبار `shows view for legacy xls files and disables blocked files`.

### 2.3 نقص: لا يوجد اختصار للوحة التحكم بعد فتح/استرداد مساحة عمل
- **المشكلة:** `WorkspaceManagerPage` كانت تربط فقط `onOpenFiles` في لوحة الاسترداد، ولا يوجد زر للذهاب إلى لوحة التحكم.
- **الإصلاح:**
  - إضافة زر ثانوي «فتح لوحة التحكم» (`goToDashboard`: `فتح لوحة التحكم` / `Open dashboard`) بجانب «الانتقال إلى ملفات المساحة»، مع ربط `onOpenDashboard={() => setPage('dashboard')}` في `App.tsx`.
  - إضافة مفتاح الترجمة في `ar.json` و`en.json` (مجموع المفاتيح متساوٍ: 1311 == 1311، لا مفاتيح ناقصة).
- **التحقق:** اختبار `offers files and dashboard shortcuts after opening a workspace`.

### 2.4 تنسيق: النوافذ المنبثقة لا تتلاءم مع الشاشات الصغيرة
- **المشكلة:** `DialogContent` كانت تستخدم `bg-background max-w-lg` بدون قدرة على التمرير، ففي الشاشات الصغيرة أو المحتوى الطويل (مثل نافذة التحرير أو حذف الهيكل) يتجاوز المحتوى الشاشة.
- **الإصلاح (`dialog.tsx`):** `bg-card w-[calc(100vw-1.5rem)] max-h-[90vh] overflow-y-auto`، مع الحفاظ على `max-w-lg` لأجهزة الديسكتوب.

### 2.5 تنسيق: تباين ضعيف في Alert destructive، وألوان خام غير 语义ية
- **المشكلة:** `Alert` variant destructive كانت `bg-card text-destructive` (ضعف التباين)، والعديد من الصفحات كانت تستخدم درجات ألوان خام (`text-red-700`, `text-emerald-600`, `text-amber-700`, `bg-amber-500/5`) غير متناسقة مع أنظمة التصميم عالية التباين.
- **الإصلاح:**
  - `alert.tsx`: `border-destructive/60 bg-destructive/10 text-destructive` (تباين أقوى).
  - `AuditPage.tsx`، `OperationPreview.tsx`، `MergeDialog.tsx`، `IntegrityCheckPanel.tsx`: استبدال الألوان الخام برموز semantic (`text-destructive`، `text-warning`، `text-success`، `bg-destructive/10`، `bg-warning/10`).
- **التحقق:** `grep` يؤكد عدم وجود ألوان خام متبقية في الواجهة.

## 3. الاختبارات والجودة (QA Gates)

تم تشغيل جميع البوابات وانتهت ناجحة:

| البوابة | النتيجة |
|---|---|
| `ruff check` | ✅ جميع الفحوصات متوقفة |
| `ruff format --check` | ✅ 243 ملفًا منسّقًا |
| `mypy --config-file pyproject.toml` | ✅ 178 ملفًا، لا أخطاء |
| `lint-imports` | ✅ 7 عقود مقبولة، 0 مكسورة |
| `pytest` (الخلفية) | ✅ 608 ناجح، 3 ملغاة |
| `tsc -b` (الواجهة) | ✅ |
| `eslint . --max-warnings=0` | ✅ |
| `vitest run` (الواجهة) | ✅ 75 ناجح (14 ملفًا) |
| `npm run build` | ✅ بناء الإنتاج سليم |
| `check_offline_dist.py` | ✅ 34 ملفًا، لا مراجع خارجية |
| `check_licenses.py` | ✅ لا تراخيص GPL/AGPL/LGPL/تجارية |

## 4. خلاصة التدقيق

- **الأخطاء (Errors):** لا توجد أخطاء وظيفية أو بناء بعد الإصلاح؛ تم إصلاح خطأ Mypy في `dashboard_store.py` وخطأ الاختبار في DELETE (الجسم المطلوب `json={"confirm": true}` عبر `client.request`).
- **التعارضات (Conflicts):** تم حل تعارض مسار تصدير المطابقة، وعدم التناسق بين `DashboardPage` و`FilesPage` في زر فتح المحرر، وعدم تزامن بيانات لوحة التحكم مع التشغيلات المتعددة.
- **النقص (Gaps):** تم سد نقص التنسيق في تقارير XLSX، والنقص في الترجمة العربية للتقارير، والنقص في اختصار لوحة التحكم بعد الاسترداد، والنقص في تباين Alert والتوافق مع الشاشات الصغيرة للنوافذ المنبثقة.

**الالتزام النهائي:** `6a66bb7` على `main`.
