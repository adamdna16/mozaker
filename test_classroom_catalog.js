"use strict";

const assert = require("node:assert/strict");
const { normalize } = require("./web/classroom-catalog.js");

const catalog = normalize({
  grades: [
    { name: " الصف الأول ", subjects: [" رياضيات ", "لغة عربية", "رياضيات", "", null] },
    "الصف الثاني",
    { name: "الصف الأول", subjects: ["مادة مكررة"] },
    { name: "", subjects: ["تجاهل"] },
    { name: "صف بلا مواد", subjects: "غير صالح" },
    null,
  ],
});

assert.deepEqual(catalog, [
  { name: "الصف الأول", subjects: ["رياضيات", "لغة عربية"] },
  { name: "الصف الثاني", subjects: [] },
  { name: "صف بلا مواد", subjects: [] },
]);
assert.deepEqual(normalize(null), []);
assert.deepEqual(normalize({ grades: "not-an-array" }), []);
assert.deepEqual(normalize({ grades: [{ name: 7 }, { name: "صحيح", subjects: [1, "علوم"] }] }), [
  { name: "صحيح", subjects: ["علوم"] },
]);

console.log("classroom catalog tests: 4 assertions passed");
