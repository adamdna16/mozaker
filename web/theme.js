(function () {
    const KEY = "mz_theme";
    function get() {
        try { return JSON.parse(localStorage.getItem(KEY)) || "gold"; } catch (e) { return "gold"; }
    }
    function set(t) {
        document.documentElement.dataset.theme = t;
        try { localStorage.setItem(KEY, JSON.stringify(t)); } catch (e) { /* التخزين مش متاح */ }
        document.querySelectorAll(".sw").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.t === t)));
    }
    document.querySelectorAll(".sw").forEach(b => b.addEventListener("click", () => set(b.dataset.t)));
    set(get());
})();