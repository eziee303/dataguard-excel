// Phase 10 Release Candidate E2E (IMPLEMENTATION_ROADMAP §Phase 10, SRS AC-01..AC-19):
// Runs against the frozen standalone bundle (or dev stack) and verifies:
//   - OTP sign-in, brand logo rendering, Arabic RTL shell
//   - Workbook import + validation rules + brief counts
//   - Cleaning proposals + non-destructive "new_column" apply + Spreadsheet editor + atomic Save
//   - Cross-sheet matching with auto-suggest + exact character-length ("length") comparator,
//     KPI similarity report, interactive Matched / A-only / B-only tables, and Excel/CSV exports
//   - Byte-identical verified Export + tamper-evident Audit Log chain verification
//   - System Status, Dark mode, English LTR, 390px mobile viewport, axe-core (0 violations),
//     0 console/page errors, and Test J (0 external network requests).
import { createHash } from "node:crypto";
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
const sha = (buf) => createHash("sha256").update(buf).digest("hex");
const nav = (name) =>
  page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
const cell = (index, col) =>
  page.locator(`.ag-row[row-index="${index}"] .ag-cell[col-id="c${col}"]`);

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

try {
  // 1. OTP Sign-in + Brand Logo + RTL shell
  await page.goto(otpUrl);
  await page.getByLabel("اسم مساحة العمل الجديدة").waitFor({ timeout: 30000 });
  results.initialDir = await page.evaluate(() => document.documentElement.dir);
  results.brandLogoLoaded = await page.evaluate(() => {
    const imgs = [...document.querySelectorAll("img")];
    return imgs.some((img) => img.complete && img.naturalWidth > 0);
  });
  await axe("workspaces");

  await page.getByLabel("اسم مساحة العمل الجديدة").fill("مساحة إصدار V1");
  await page.getByRole("button", { name: "إنشاء" }).click();
  await page.getByText("مساحة إصدار V1").waitFor();
  await page.getByRole("button", { name: "فتح" }).click();
  await page.getByRole("button", { name: "الانتقال إلى ملفات المساحة" }).click();

  // 2. Import dirty_quality.xlsx + matching_pair.xlsx
  await page
    .getByLabel("اختيار ملفات")
    .setInputFiles([`${fx}/dirty_quality.xlsx`, `${fx}/matching_pair.xlsx`]);
  await page.getByRole("button", { name: "استيراد" }).click();
  await page.waitForFunction(
    () => !document.body.innerText.includes("قيد التحليل"),
    null,
    { timeout: 60000 },
  );
  const fileList = page.getByRole("list", { name: "قائمة الملفات" });
  await fileList.getByText("dirty_quality.xlsx").waitFor();
  await fileList.getByText("matching_pair.xlsx").waitFor();
  await page.screenshot({ path: `${shots}/01-files-imported.png`, fullPage: true });
  await axe("files");
  step("imported 2 workbooks");

  // 3. Validation
  await nav("التحقق");
  await page.getByRole("heading", { name: "التحقق من البيانات" }).waitFor();
  await page.getByRole("button", { name: "إضافة قاعدة" }).click();
  let dlg = page.getByRole("dialog");
  await dlg.getByLabel("نوع القاعدة").selectOption({ label: "خلايا فارغة" });
  await dlg.getByLabel("التطبيق على").selectOption("sheet");
  await dlg.getByRole("button", { name: "حفظ القاعدة" }).click();
  await dlg.waitFor({ state: "detached" });

  await page.getByRole("button", { name: "تشغيل التحقق" }).click();
  await page.getByRole("list", { name: "حسب الخطورة" }).waitFor({ timeout: 60000 });
  results.validationIssues = await page.getByText("الخلية فارغة.").count();
  await axe("validation");
  step("validation", `empty=${results.validationIssues}`);

  // 4. Cleaning -> Apply as New Column -> Grid inspection -> Atomic Save
  await nav("التنظيف");
  await page.getByRole("heading", { name: "تنظيف البيانات" }).waitFor();
  // Scope cleaning to dirty_quality.xlsx so single-file apply completes in one click
  const fileScopeCheckboxes = page.getByRole("checkbox", { name: /dirty_quality\.xlsx|matching_pair\.xlsx/ });
  if ((await fileScopeCheckboxes.count()) >= 2) {
    const mpBox = page.getByRole("checkbox", { name: /matching_pair\.xlsx/ });
    if (await mpBox.isChecked()) await mpBox.uncheck();
  }
  await page.getByRole("button", { name: "إنشاء الاقتراحات" }).click();
  await page.getByRole("list", { name: "حسب الحالة" }).waitFor({ timeout: 60000 });
  await page.getByRole("checkbox", { name: "تحديد اقتراح B3" }).check();
  await page.getByRole("button", { name: "اعتماد المحدد (1)" }).click();
  await page.getByText(/تم تحديث القرارات: 1/).waitFor();

  await page.getByLabel("اسم العمود الجديد (اختياري)").fill("الاسم المنظف");
  await page.getByRole("button", { name: "إضافة عمود بالقيم المعدّلة (1)" }).click();
  const appliedBanner = page.getByText(/تمت إضافة العمود الجديد/);
  await appliedBanner.waitFor({ timeout: 30000 });
  results.newColumnBanner = (await appliedBanner.innerText()).replace(/\s+/g, " ");
  await page.screenshot({ path: `${shots}/02-cleaning-new-column.png`, fullPage: true });
  await axe("cleaning-new-column");
  step("cleaning new column", results.newColumnBanner);

  // Open B3 in the grid, verify original B3 preserved + new column H added, then Save
  await page
    .getByRole("button", { name: /الانتقال إلى الخلية dirty_quality\.xlsx › البيانات › B3/ })
    .click();
  await page.getByRole("heading", { name: "dirty_quality.xlsx" }).waitFor();
  await cell(2, 2).filter({ hasText: /فاطمة {3}عبد/ }).waitFor({ timeout: 20000 });
  results.originalPreservedInB3 = true;
  await page.getByRole("button", { name: "حفظ", exact: true }).click();
  await page.getByText(/تم حفظ إصدار جديد|الإصدار 2/).first().waitFor({ timeout: 60000 });
  results.savedAfterNewColumn = true;
  await page.screenshot({ path: `${shots}/03-grid-saved-new-column.png`, fullPage: true });
  await axe("grid");
  step("grid saved after new column");

  // 5. Cross-sheet Matching + Length Comparator + Report KPIs + Tables + XLSX/CSV Export
  await nav("المطابقة");
  await page.getByRole("heading", { name: "المطابقة واكتشاف التكرار" }).waitFor();
  await page.getByLabel("الاسم", { exact: true }).fill("مطابقة شاملة مع طول الهاتف");
  const srcSelect = page.getByLabel("الورقة المصدر");
  const srcOpt = srcSelect.locator("option", { hasText: "الطلاب" });
  await srcOpt.waitFor({ state: "attached" });
  await srcSelect.selectOption(await srcOpt.getAttribute("value"));
  const tgtSelect = page.getByLabel("الورقة الهدف");
  const tgtOpt = tgtSelect.locator("option", { hasText: "السجل" });
  await tgtOpt.waitFor({ state: "attached" });
  await tgtSelect.selectOption(await tgtOpt.getAttribute("value"));

  const rulesTable = page.getByRole("table", { name: "الحقول المقارنة" });
  await rulesTable.locator("tbody tr").first().waitFor({ timeout: 20000 });
  const compSelects = rulesTable.getByLabel("طريقة المقارنة");
  const ruleCount = await compSelects.count();
  results.suggestedRules = ruleCount;
  // Switch the last suggested rule (phone) to exact character-length = 10
  await compSelects.nth(ruleCount - 1).selectOption("length");
  const lenInput = rulesTable.getByLabel("عدد الأحرف المطلوب");
  await lenInput.fill("10");

  await page.getByRole("button", { name: "حفظ الملف" }).click();
  await page.getByRole("heading", { name: "تعديل ملف المطابقة" }).waitFor({ timeout: 20000 });
  await page.getByRole("button", { name: "تشغيل المطابقة" }).click();

  // Wait for the new RunReportSection KPI summary
  await page.getByRole("heading", { name: "ملخص وتقرير المطابقة" }).waitFor({ timeout: 60000 });
  await page.getByText("نسبة التشابه بين الملفين").waitFor();
  await page.getByText("السجلات المتطابقة").first().waitFor();
  await page.getByText("موجودة في الملف A فقط").waitFor();
  await page.getByText("موجودة في الملف B فقط").waitFor();
  await page.screenshot({ path: `${shots}/04-matching-kpi-report.png`, fullPage: true });
  await axe("matching-kpi-report");

  // Interactive list 1: Matched records + Excel & CSV downloads
  await page.getByRole("button", { name: "عرض السجلات المتطابقة" }).click();
  const matchedTable = page.getByRole("table", { name: "السجلات المتطابقة" });
  await matchedTable.waitFor();
  results.matchedTableRows = (await matchedTable.locator("tbody tr").count());

  const [xlsxDl] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "تصدير Excel" }).click(),
  ]);
  const xlsxBuf = readFileSync(await xlsxDl.path());
  results.matchedXlsxZipMagic = xlsxBuf.subarray(0, 2).toString("utf8") === "PK";

  const [csvDl] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "تصدير CSV" }).click(),
  ]);
  const csvBuf = readFileSync(await csvDl.path());
  results.matchedCsvUtf8Bom =
    csvBuf[0] === 0xef && csvBuf[1] === 0xbb && csvBuf[2] === 0xbf;

  await page.screenshot({ path: `${shots}/05-matching-matched-table.png`, fullPage: true });
  await axe("matching-matched-table");

  // Interactive list 2 & 3: A-only and B-only
  await page.getByRole("button", { name: "عرض الموجودة في A فقط" }).click();
  const leftTable = page.getByRole("table", { name: "موجودة في الملف A فقط" });
  await leftTable.waitFor();
  results.leftOnlyRows = await leftTable.locator("tbody tr").count();

  await page.getByRole("button", { name: "عرض الموجودة في B فقط" }).click();
  const rightTable = page.getByRole("table", { name: "موجودة في الملف B فقط" });
  await rightTable.waitFor();
  results.rightOnlyRows = await rightTable.locator("tbody tr").count();

  // Full 3-sheet Excel report export
  const [fullXlsxDl] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "تصدير التقرير الكامل (Excel)" }).click(),
  ]);
  const fullXlsxBuf = readFileSync(await fullXlsxDl.path());
  results.fullReportXlsxZipMagic = fullXlsxBuf.subarray(0, 2).toString("utf8") === "PK";
  step(
    "matching report + exports",
    `matched=${results.matchedTableRows} A=${results.leftOnlyRows} B=${results.rightOnlyRows}`,
  );

  // 6. Verified Workbook Export (byte-identical SHA-256)
  await nav("التصدير");
  await page.getByText(/الصيغة: XLSX/).waitFor();
  await page.getByRole("button", { name: "تصدير", exact: true }).click();
  const dlLink = page.getByRole("link", { name: "تنزيل الملف" });
  await dlLink.waitFor({ timeout: 30000 });
  await page.getByText("الملف مطابق بايتياً للإصدار المحفوظ (SHA-256)").waitFor();
  const [wbDl] = await Promise.all([page.waitForEvent("download"), dlLink.click()]);
  results.exportedWorkbookSha = sha(readFileSync(await wbDl.path()));
  results.exportedWorkbookBytes = readFileSync(await wbDl.path()).length;
  await axe("export");
  step("verified export", `${results.exportedWorkbookBytes}B`);

  // 7. Tamper-Evident Audit Log verification
  await nav("سجل التدقيق");
  await page.getByRole("heading", { name: "سجل التدقيق", exact: true }).waitFor();
  await page.getByRole("button", { name: "التحقق من سلامة السجل" }).click();
  await page.getByText(/السجل سليم/).waitFor();
  results.auditChainValid = true;
  await page.screenshot({ path: `${shots}/06-audit-verified.png`, fullPage: true });
  await axe("audit");
  step("audit chain valid");

  // 8. System Status + Dark Mode + English LTR + Mobile Viewport
  await nav("حالة النظام");
  await axe("system-light");

  // Toggle theme -> Dark mode
  const themeBtn = page.getByRole("button", { name: /المظهر|الوضع|داكن|فاتح/ }).first();
  if (await themeBtn.count()) {
    await themeBtn.click();
    await page.waitForTimeout(200);
    await axe("system-dark");
  }

  // Mobile viewport overflow check
  await page.setViewportSize({ width: 390, height: 844 });
  await page.waitForTimeout(300);
  results.mobileOverflow = await page.evaluate(
    () => document.documentElement.scrollWidth - window.innerWidth,
  );
  await page.setViewportSize({ width: 1440, height: 1100 });

  // Switch to English / LTR
  await page.getByRole("button", { name: /English/ }).click();
  await page.waitForFunction(() => document.documentElement.dir === "ltr");
  results.switchedToLtr = await page.evaluate(() => document.documentElement.dir);
  await page.screenshot({ path: `${shots}/07-english-ltr.png`, fullPage: true });
  await axe("english-ltr");
  step("english ltr + dark + mobile", `overflow=${results.mobileOverflow}`);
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
if (results.initialDir !== "rtl" || !results.brandLogoLoaded) process.exitCode = 1;
if (!results.originalPreservedInB3 || !results.savedAfterNewColumn) process.exitCode = 1;
if (!results.matchedXlsxZipMagic || !results.matchedCsvUtf8Bom || !results.fullReportXlsxZipMagic)
  process.exitCode = 1;
if (!results.auditChainValid || results.switchedToLtr !== "ltr") process.exitCode = 1;
if (results.mobileOverflow > 0) process.exitCode = 1;
if (axeBad.length || errors.length || external.length) process.exitCode = 1;

console.log("RESULTS", JSON.stringify(results, null, 2));
await browser.close();
