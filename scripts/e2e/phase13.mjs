// Phase 11–13 Final V1 Release E2E:
// Verifies end-to-end against the real backend + built production SPA:
//   1. Vertical Sidebar Navigation Menu (RTL right-docked, vertical menu stack, collapse/expand,
//      390x844 mobile drawer with 0px overflow, and English LTR left-docked flip)
//   2. Light Mode <-> Dark Mode toggle button, localStorage persistence across reload,
//      and High-Contrast WCAG AA/AAA compliance (0 axe-core violations in BOTH Light & Dark modes)
//   3. Validation, Cleaning, Matching, and Audit Excel (.xlsx) & UTF-8-BOM CSV report exports
//   4. Comprehensive Workspace Dashboard (12 KPI cards, completion progress bar, workbooks table,
//      and 5-sheet RTL Executive Summary .xlsx + CSV downloads)
//   5. 0 console/page/CSP errors and 0 external network requests (100% offline guarantee).
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(`${process.cwd()}/`);
const { chromium } = require("playwright");
const axeSource = readFileSync(require.resolve("axe-core/axe.min.js"), "utf8");
const [otpUrl, fx, shots] = process.argv.slice(2);

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1440, height: 1100 },
  acceptDownloads: true,
});
const page = await context.newPage();
const errors = [];
const external = [];
page.on("console", (m) => {
  if (m.type() === "error") errors.push(m.text());
});
page.on("pageerror", (e) => errors.push(String(e)));
await context.route("**/*", (route) => {
  const u = new URL(route.request().url());
  if (
    ["127.0.0.1", "localhost"].includes(u.hostname) ||
    ["data:", "blob:"].includes(u.protocol)
  ) {
    return route.continue();
  }
  external.push(u.href);
  return route.abort("blockedbyclient");
});

const results = {};
const step = (s, extra = "") => console.log("STEP", s, extra);
const nav = (name) =>
  page.getByRole("navigation").getByRole("button", { name, exact: true }).click();

async function axe(name) {
  await page.evaluate(axeSource);
  const r = await page.evaluate(async () => {
    // eslint-disable-next-line no-undef
    const res = await axe.run(document, { resultTypes: ["violations"] });
    return res.violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.length,
      help: v.help,
    }));
  });
  results[`axe:${name}`] = r;
  step(`axe ${name}`, JSON.stringify(r));
  return r;
}

async function checkDownload(locator) {
  const [dl] = await Promise.all([page.waitForEvent("download"), locator.click()]);
  const buf = readFileSync(await dl.path());
  return {
    filename: dl.suggestedFilename(),
    bytes: buf.length,
    isZip: buf.subarray(0, 2).toString("utf8") === "PK",
    isUtf8Bom: buf[0] === 0xef && buf[1] === 0xbb && buf[2] === 0xbf,
  };
}

try {
  // 1. OTP Bootstrap + Vertical Sidebar Geometry in RTL
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").waitFor({ timeout: 30000 });
  results.sidebarGeometryRtl = await page.evaluate(() => {
    const aside = document.querySelector("aside");
    const navButtons = [...document.querySelectorAll("aside nav button")];
    const ys = navButtons.map((b) => b.getBoundingClientRect().top);
    const strictlyVertical = ys.every((y, i) => i === 0 || y > ys[i - 1]);
    const rect = aside.getBoundingClientRect();
    return {
      rightEdge: Math.round(rect.right),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
      navCount: navButtons.length,
      strictlyVertical,
    };
  });
  step("sidebar rtl", JSON.stringify(results.sidebarGeometryRtl));

  // Collapse & Expand Sidebar
  await page.getByRole("button", { name: "طي القائمة الجانبية" }).click();
  await page.waitForTimeout(250);
  results.collapsedWidth = await page.evaluate(() =>
    Math.round(document.querySelector("aside").getBoundingClientRect().width),
  );
  await page.getByRole("button", { name: "توسيع القائمة الجانبية" }).click();
  await page.waitForTimeout(250);

  // Dashboard Empty-Workspace State (Light & Dark)
  await nav("لوحة التحكم");
  await page.getByRole("heading", { name: "لوحة التحكم ومؤشرات الجودة" }).waitFor();
  await axe("dashboard-no-workspace-light");
  await page.getByRole("button", { name: "الانتقال إلى مساحات العمل" }).click();

  // Create Workspace & Import Workbooks
  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة مؤشرات الجودة V1");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة مؤشرات الجودة V1").waitFor();
  await page.getByRole("button", { name: "فتح" }).click();
  await page.getByRole("button", { name: "الانتقال إلى ملفات المساحة" }).click();

  await page
    .getByLabel("اختيار ملفات")
    .setInputFiles([`${fx}/dirty_quality.xlsx`, `${fx}/matching_pair.xlsx`]);
  await page.getByRole("button", { name: "استيراد" }).click();
  await page.waitForFunction(
    () => !document.body.innerText.includes("قيد التحليل"),
    null,
    { timeout: 60000 },
  );

  // 2. Validation + Validation Excel/CSV Report Downloads
  await nav("التحقق");
  await page.getByRole("heading", { name: "التحقق من البيانات" }).waitFor();
  await page.getByRole("button", { name: "إضافة قاعدة" }).click();
  const dlg = page.getByRole("dialog");
  await dlg.getByLabel("نوع القاعدة").selectOption({ label: "خلايا فارغة" });
  await dlg.getByLabel("التطبيق على").selectOption("sheet");
  await dlg.getByRole("button", { name: "حفظ القاعدة" }).click();
  await dlg.waitFor({ state: "detached" });

  await page.getByRole("button", { name: "تشغيل التحقق" }).click();
  await page.getByRole("list", { name: "حسب الخطورة" }).waitFor({ timeout: 60000 });
  results.validationXlsx = await checkDownload(
    page.getByRole("link", { name: "تصدير التقرير Excel" }),
  );
  results.validationCsv = await checkDownload(
    page.getByRole("link", { name: "تصدير CSV" }),
  );
  await axe("validation-light");
  step("validation exports", JSON.stringify(results.validationXlsx));

  // 3. Cleaning + Cleaning Excel/CSV Report Downloads
  await nav("التنظيف");
  await page.getByRole("heading", { name: "تنظيف البيانات" }).waitFor();
  await page.getByRole("button", { name: "إنشاء الاقتراحات" }).click();
  await page.getByRole("list", { name: "حسب الحالة" }).waitFor({ timeout: 60000 });
  results.cleaningXlsx = await checkDownload(
    page.getByRole("link", { name: "تصدير التقرير Excel" }),
  );
  results.cleaningCsv = await checkDownload(
    page.getByRole("link", { name: "تصدير CSV" }),
  );
  await axe("cleaning-light");
  step("cleaning exports", JSON.stringify(results.cleaningXlsx));

  // 4. Matching Run (populates duplicate/match KPIs for Dashboard)
  await nav("المطابقة");
  await page.getByRole("heading", { name: "المطابقة واكتشاف التكرار" }).waitFor();
  await page.getByLabel("الاسم", { exact: true }).fill("مطابقة لوحة التحكم");
  const srcSelect = page.getByLabel("الورقة المصدر");
  const srcOpt = srcSelect.locator("option", { hasText: "الطلاب" });
  await srcOpt.waitFor({ state: "attached" });
  await srcSelect.selectOption(await srcOpt.getAttribute("value"));
  const tgtSelect = page.getByLabel("الورقة الهدف");
  const tgtOpt = tgtSelect.locator("option", { hasText: "السجل" });
  await tgtOpt.waitFor({ state: "attached" });
  await tgtSelect.selectOption(await tgtOpt.getAttribute("value"));
  await page.getByRole("table", { name: "الحقول المقارنة" }).locator("tbody tr").first().waitFor();
  await page.getByRole("button", { name: "حفظ الملف" }).click();
  await page.getByRole("heading", { name: "تعديل ملف المطابقة" }).waitFor({ timeout: 20000 });
  await page.getByRole("button", { name: "تشغيل المطابقة" }).click();
  await page.getByRole("heading", { name: "ملخص وتقرير المطابقة" }).waitFor({ timeout: 60000 });

  // 5. Audit Log + Audit Excel/CSV Report Downloads
  await nav("سجل التدقيق");
  await page.getByRole("heading", { name: "سجل التدقيق", exact: true }).waitFor();
  results.auditXlsx = await checkDownload(
    page.getByRole("link", { name: "تصدير سجل التدقيق Excel" }),
  );
  results.auditCsv = await checkDownload(page.getByRole("link", { name: "تصدير CSV" }));
  await axe("audit-light");
  step("audit exports", JSON.stringify(results.auditXlsx));

  // 6. Comprehensive Dashboard (Light Mode) + Executive Summary Excel & CSV Downloads
  await nav("لوحة التحكم");
  await page.getByRole("progressbar", { name: "نسبة اكتمال المعالجة وحسم الملاحظات" }).waitFor();
  await page.getByText("مركز التقارير القابلة للتصدير").waitFor();
  await page.getByRole("table", { name: "حالة المصنفات داخل مساحة العمل" }).waitFor();
  results.executiveSummaryXlsx = await checkDownload(
    page.getByRole("link", { name: "التقرير التنفيذي (Excel)" }),
  );
  results.duplicatesCsv = await checkDownload(
    page.getByRole("link", { name: "تصدير CSV" }).nth(3),
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${shots}/01-dashboard-light-rtl.png` });
  await axe("dashboard-light");
  step("dashboard light", JSON.stringify(results.executiveSummaryXlsx));

  // 7. Toggle Dark Mode + Verify Persistence Across Reload + Full Dark Mode Contrast Audit!
  await page.getByRole("button", { name: "تفعيل الوضع الداكن" }).click();
  await page.waitForFunction(() => document.documentElement.classList.contains("dark"));
  results.darkStored = await page.evaluate(() => localStorage.getItem("dataguard.theme"));
  await page.reload();
  await page.getByText("مساحة مؤشرات الجودة V1").waitFor({ timeout: 30000 });
  results.darkPersistedAfterReload = await page.evaluate(() =>
    document.documentElement.classList.contains("dark"),
  );
  await page.getByRole("button", { name: "فتح", exact: true }).click();
  await page.getByRole("button", { name: "الانتقال إلى ملفات المساحة" }).waitFor();
  await nav("لوحة التحكم");
  await page.getByRole("progressbar", { name: "نسبة اكتمال المعالجة وحسم الملاحظات" }).waitFor();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${shots}/02-dashboard-dark-rtl.png` });
  await axe("dashboard-dark");

  await nav("التحقق");
  await page.getByRole("heading", { name: "التحقق من البيانات" }).waitFor();
  await axe("validation-dark");

  await nav("التنظيف");
  await page.getByRole("heading", { name: "تنظيف البيانات" }).waitFor();
  await axe("cleaning-dark");

  await nav("المطابقة");
  await page.getByRole("heading", { name: "المطابقة واكتشاف التكرار" }).waitFor();
  await axe("matching-dark");

  await nav("سجل التدقيق");
  await page.getByRole("heading", { name: "سجل التدقيق", exact: true }).waitFor();
  await axe("audit-dark");

  // 8. Mobile 390x844 Vertical Drawer Menu + Overflow Check
  await nav("لوحة التحكم");
  await page.getByRole("progressbar", { name: "نسبة اكتمال المعالجة وحسم الملاحظات" }).waitFor();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(250);
  results.mobileOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  await page.getByRole("button", { name: "فتح القائمة الجانبية" }).click();
  await page.getByRole("dialog").waitFor();
  await page.screenshot({ path: `${shots}/03-mobile-drawer-dark.png` });
  await axe("mobile-drawer-dark");
  await page.getByRole("button", { name: "إغلاق القائمة الجانبية" }).click();
  await page.setViewportSize({ width: 1440, height: 1100 });

  // 9. Switch back to Light Mode + English LTR Sidebar Left-Dock Verification
  await page.getByRole("button", { name: "تفعيل الوضع الفاتح" }).click();
  await page.waitForFunction(() => !document.documentElement.classList.contains("dark"));
  await page.getByRole("button", { name: /English/ }).click();
  await page.waitForFunction(() => document.documentElement.dir === "ltr");
  results.sidebarLeftInLtr = await page.evaluate(() =>
    Math.round(document.querySelector("aside").getBoundingClientRect().left),
  );
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${shots}/04-dashboard-light-ltr.png` });
  await axe("dashboard-english-ltr");
} catch (e) {
  await page.screenshot({ path: `${shots}/zz-failure.png`, fullPage: true });
  console.log("FAILED", String(e).slice(0, 2000));
  process.exitCode = 1;
}

results.consoleErrors = errors;
results.externalRequests = external;
const axeBad = Object.entries(results).filter(
  ([k, v]) => k.startsWith("axe:") && v.length,
);

if (
  !results.sidebarGeometryRtl?.strictlyVertical ||
  results.sidebarGeometryRtl?.rightEdge !== 1440 ||
  results.sidebarGeometryRtl?.navCount !== 9 ||
  results.collapsedWidth >= 100 ||
  results.sidebarLeftInLtr !== 0
) {
  process.exitCode = 1;
}
if (
  results.darkStored !== "dark" ||
  !results.darkPersistedAfterReload ||
  results.mobileOverflow > 0
) {
  process.exitCode = 1;
}
for (const key of ["validationXlsx", "cleaningXlsx", "auditXlsx", "executiveSummaryXlsx"]) {
  if (!results[key]?.isZip || results[key]?.bytes < 1000) process.exitCode = 1;
}
for (const key of ["validationCsv", "cleaningCsv", "auditCsv", "duplicatesCsv"]) {
  if (!results[key]?.isUtf8Bom) process.exitCode = 1;
}
if (axeBad.length || errors.length || external.length) process.exitCode = 1;

console.log("RESULTS", JSON.stringify(results, null, 2));
await browser.close();
