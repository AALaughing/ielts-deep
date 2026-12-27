import assert from "node:assert/strict";
import { formatScoreSummaryCard } from "../static/js/ui.js";

// 1. Empty records
for (const sectionName of ["听力", "阅读"]) {
  const card = formatScoreSummaryCard(
    {
      full: { attempts: 0, avgRaw: null, maxScore: 40, bestRaw: null, recent5Avg: null },
      partial: { attempts: 0, earned: 0, possible: 0, accuracyPct: null },
      all: { attempts: 0, earned: 0, possible: 0, accuracyPct: null },
    },
    sectionName,
  );
  assert.equal(card.label, `${sectionName}成绩`);
  assert.equal(card.valueHtml, "—");
  assert.equal(card.hintText, "暂无记录");
}

// 2. Partial-only records (12/13, 13/13 -> 96.2%)
for (const sectionName of ["听力", "阅读"]) {
  const card = formatScoreSummaryCard(
    {
      full: { attempts: 0, avgRaw: null, maxScore: 40, bestRaw: null, recent5Avg: null },
      partial: { attempts: 2, earned: 25, possible: 26, accuracyPct: 96.2 },
      all: { attempts: 2, earned: 25, possible: 26, accuracyPct: 96.2 },
    },
    sectionName,
  );
  assert.equal(card.label, `${sectionName}练习正确率`);
  assert.equal(card.valueHtml, "96.2<small>%</small>");
  assert.equal(card.hintText, `2 场，共 25/26，暂无${sectionName}整科记录`);
}

// 3. Full-only (34/40)
for (const sectionName of ["听力", "阅读"]) {
  const card = formatScoreSummaryCard(
    {
      full: { attempts: 1, avgRaw: 34, maxScore: 40, bestRaw: 34, recent5Avg: 34 },
      partial: { attempts: 0, earned: 0, possible: 0, accuracyPct: null },
      all: { attempts: 1, earned: 34, possible: 40, accuracyPct: 85.0 },
    },
    sectionName,
  );
  assert.equal(card.label, `${sectionName}整科均分`);
  assert.equal(card.valueHtml, "34<small> / 40</small>");
  assert.equal(card.hintText, "整科 1 场 · 近5场 34");
}

// 4. Mixed full (34/40) + partial (25/26 = 96.2%) -> all 59/66 = 89.4%
for (const sectionName of ["听力", "阅读"]) {
  const card = formatScoreSummaryCard(
    {
      full: { attempts: 1, avgRaw: 34, maxScore: 40, bestRaw: 34, recent5Avg: 34 },
      partial: { attempts: 2, earned: 25, possible: 26, accuracyPct: 96.2 },
      all: { attempts: 3, earned: 59, possible: 66, accuracyPct: 89.4 },
    },
    sectionName,
  );
  assert.equal(card.label, `${sectionName}整科均分`);
  assert.equal(card.valueHtml, "34<small> / 40</small>");
  assert.equal(card.hintText, "整科 1 场 · 近5场 34 · 其他练习 96.2% · 综合 89.4%");
}

// 5. Zero-score edge cases (0 full & 0% partial) do not fall back to empty dash
{
  const fullZero = formatScoreSummaryCard(
    {
      full: { attempts: 1, avgRaw: 0, maxScore: 40, bestRaw: 0, recent5Avg: 0 },
      partial: { attempts: 0, earned: 0, possible: 0, accuracyPct: null },
      all: { attempts: 1, earned: 0, possible: 40, accuracyPct: 0 },
    },
    "听力",
  );
  assert.equal(fullZero.label, "听力整科均分");
  assert.equal(fullZero.valueHtml, "0<small> / 40</small>");

  const partialZero = formatScoreSummaryCard(
    {
      full: { attempts: 0, avgRaw: null, maxScore: 40, bestRaw: null, recent5Avg: null },
      partial: { attempts: 1, earned: 0, possible: 10, accuracyPct: 0 },
      all: { attempts: 1, earned: 0, possible: 10, accuracyPct: 0 },
    },
    "阅读",
  );
  assert.equal(partialZero.label, "阅读练习正确率");
  assert.equal(partialZero.valueHtml, "0<small>%</small>");
}

console.log("Score summary cards formatting tests passed.");
