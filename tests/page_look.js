// What the panel or the viewer has on screen now, read in the page by browser.mjs.
(() => {
    const seen = (e) => !!e && e.checkVisibility({opacityProperty: true, visibilityProperty: true});
    const box = (e) => { const r = e.getBoundingClientRect(); return {left: r.left, top: r.top, right: r.right, bottom: r.bottom}; };
    const about = (e) => {
        if (!seen(e)) return null;
        const style = getComputedStyle(e);
        let opacity = 1;
        for (let up = e; up; up = up.parentElement) opacity *= getComputedStyle(up).opacity;
        return {text: e.innerText.replace(/\s+/g, " ").trim(), box: box(e), size: parseFloat(style.fontSize), color: style.color, opacity};
    };
    const dial = (e) => {
        if (!seen(e)) return null;
        const img = e.querySelector("img"), value = (name) => parseFloat(getComputedStyle(e).getPropertyValue(name)) / 180, [before, after] = [value("--before"), value("--after")];
        return {box: box(e), share: after, low: Math.min(before, after), high: Math.max(before, after), picture: seen(img) && img.naturalWidth ? img.src.split("/").pop() : null};
    };
    const swing = (li) => {
        const get = (name) => about(li.querySelector(name));
        return {
            box: box(li), text: li.innerText.replace(/\s+/g, " ").trim(), dial: dial(li.querySelector(".dial")),
            title: get(".what")?.text, odds: get(".odds")?.text, causes: get(".causes")?.text, state: li.querySelector(".state")?.textContent,
            fresh: li.classList.contains("fresh"), buttons: [...li.querySelectorAll(".buttons button")].filter(seen).map(about),
        };
    };
    const writes = (e) => [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim());
    const id = (name) => document.getElementById(name);
    return {
        page: document.body.innerText.replace(/\s+/g, " "),
        width: [document.documentElement.scrollWidth, innerWidth],
        dial: dial(document.querySelector(".now .dial")), clock: about(document.querySelector(".now .dial time")), tab: about(document.querySelector(".now .tab")),
        pct: [about(id("p0")), about(id("p1"))], logos: [...document.querySelectorAll(".now .logo img")].filter(seen).map(box), needles: document.querySelectorAll(".needle").length,
        feed: id("feed")?.textContent ? about(id("feed")) : null, offline: about(id("offline")), warnings: about(id("warnings")), note: id("note-text")?.value, note_saved: about(id("note-saved")), kept: !!window.kept?.isConnected, rejuv: about(id("rejuv")), feed_clock: id("feed-clock")?.textContent, sync: id("sync-result")?.textContent, card: about(id("card")), teams_open: !!id("teams")?.open,
        swings: [...document.querySelectorAll("#swings > li")].filter(seen).map(swing),
        notes: about(id("notes")), problem: about(id("problem")), trend: id("trend")?.textContent, overlays: about(id("overlays")), overlaysBack: id("overlays") ? getComputedStyle(id("overlays")).backgroundColor : null, curve: id("curve") ? box(id("curve")) : null,
        fonts: {...window.canvasFonts, ...Object.fromEntries([...document.querySelectorAll("#chart text")].map((t) => [t.textContent, getComputedStyle(t).fontFamily]))},
        small: [...document.querySelectorAll("body *")].filter((e) => writes(e) && seen(e) && parseFloat(getComputedStyle(e).fontSize) < 12).map((e) => e.innerText),
    };
})()
