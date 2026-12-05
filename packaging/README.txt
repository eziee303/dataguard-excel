DataGuard Excel — برنامج سطح مكتب يعمل دون إنترنت (Windows)
============================================================

التثبيت والتشغيل
----------------
1. عند التثبيت عبر معالج Setup.exe: تُنشأ أيقونة «DataGuard Excel» على سطح المكتب وفي قائمة ابدأ تلقائياً.
2. انقر مرتين على أيقونة «DataGuard Excel» على سطح المكتب (أو شغّل DataGuardExcel.exe مباشرةً) —
   يفتح البرنامج فوراً كنافذة سطح مكتب مستقلة بدون شاشة سوداء وبدون متصفح تقليدي.
3. لإغلاق البرنامج: أغلق نافذة البرنامج مباشرةً بزر (X)، أو استخدم «إيقاف الخادم» من تبويب «حالة النظام».

إذا نقرت على الأيقونة مرة ثانية والبرنامج مفتوح، تُفتح نافذة البرنامج العاملة نفسها.

ملاحظات
-------
- لا يحتاج إلى تثبيت Python ولا إلى إنترنت، ولا يقبل اتصالات إلا من الجهاز نفسه (127.0.0.1).
- بياناتك (مساحات العمل والإصدارات والسجل) محفوظة في:
  %LOCALAPPDATA%\DataGuardExcel\data
  وليست داخل مجلد البرنامج؛ يمكنك ترقية البرنامج أو إعادة تثبيته دون فقدها.
- الملفات المصدَّرة تُحفظ عبر نافذة التنزيل، أو في مجلد التصدير المحدد في الإعدادات
  (الافتراضي: المستندات\DataGuardExcel Exports).
- البرنامج غير موقّع رقمياً افتراضياً: قد يعرض Windows SmartScreen تحذيراً عند أول تشغيل —
  اختر «مزيد من المعلومات» ثم «تشغيل على أي حال».
- دليل المستخدم العربي المختصر: USER_GUIDE_AR.md
- القيود المعروفة وحدود الإصدار الأول: KNOWN_LIMITATIONS.md
- تراخيص المكتبات المضمنة: THIRD_PARTY_LICENSES.md

DataGuard Excel — Offline Windows Desktop Application
-----------------------------------------------------
Double-click the "DataGuard Excel" Desktop icon (or DataGuardExcel.exe) to open the standalone
desktop window immediately (no console window). Close the window to stop the app cleanly.
Your data lives in %LOCALAPPDATA%\DataGuardExcel\data (preserved across upgrades/uninstalls).
Loopback only (127.0.0.1), no internet needed.
Docs in this folder: USER_GUIDE_AR.md, KNOWN_LIMITATIONS.md, THIRD_PARTY_LICENSES.md
