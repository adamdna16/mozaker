(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.MozakerCatalog = api;
})(typeof window !== "undefined" ? window : globalThis, function () {
  "use strict";

  function normalize(payload) {
    if (!payload || !Array.isArray(payload.grades)) return [];
    const seenGrades = new Set();
    return payload.grades.reduce((grades, item) => {
      const name = typeof item === "string" ? item.trim()
        : (item && typeof item.name === "string" ? item.name.trim() : "");
      if (!name || seenGrades.has(name)) return grades;
      const rawSubjects = item && typeof item === "object" && Array.isArray(item.subjects)
        ? item.subjects : [];
      const seenSubjects = new Set();
      const subjects = rawSubjects.reduce((result, subject) => {
        if (typeof subject !== "string") return result;
        const clean = subject.trim();
        if (!clean || seenSubjects.has(clean)) return result;
        seenSubjects.add(clean);
        result.push(clean);
        return result;
      }, []);
      seenGrades.add(name);
      grades.push({ name, subjects });
      return grades;
    }, []);
  }

  return { normalize };
});
