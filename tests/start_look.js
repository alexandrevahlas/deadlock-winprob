// What the start page has on screen now, read in the page by browser.mjs.
(() => {
    const seen = (e) => !!e && e.checkVisibility({opacityProperty: true, visibilityProperty: true});
    const text = (e) => e.innerText.replace(/\s+/g, " ").trim();
    const writes = (e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    // A select cuts its text without a trace: its own width is compared with the width of the text.
    const short = (e) => {
        const style = getComputedStyle(e), pen = document.createElement("canvas").getContext("2d");
        pen.font = style.font;
        const chosen = e.selectedOptions[0]?.text ?? "";
        const room = e.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) - 20;  // 20 for its arrow
        return pen.measureText(style.textTransform === "uppercase" ? chosen.toUpperCase() : chosen).width > room;
    };
    const controls = [...document.querySelectorAll("button[id], input[id], select[id], a[id]")].filter(seen);
    return {
        page: text(document.body), title: document.title,
        controls: Object.fromEntries(controls.map((e) => [e.id, {text: text(e), value: e.value, checked: e.checked, disabled: !!e.disabled, href: e.href}])),
        options: Object.fromEntries(controls.filter((e) => e.tagName === "SELECT").map((e) => [e.id, [...e.options].map((o) => o.text)])),
        logos: [...document.querySelectorAll("img")].filter((e) => seen(e) && e.naturalWidth).map((e) => e.src.split("/").pop()),
        public: [...document.querySelectorAll("#public-matches li")].filter(seen).map(text),
        copied: window.copied, kept: !!window.kept?.isConnected, focus: document.activeElement?.id,
        width: [document.documentElement.scrollWidth, innerWidth],
        small: [...document.querySelectorAll("body *")].filter((e) => writes(e) && seen(e) && parseFloat(getComputedStyle(e).fontSize) < 12).map(text),
        cut: controls.filter((e) => (e.tagName === "SELECT" ? short(e) : e.tagName !== "INPUT" && e.scrollWidth > e.clientWidth + 1)).map((e) => e.id),
    };
})()
