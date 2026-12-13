// Hirist search results → KBJSON. Run on a hirist.com search page (/k/<keyword>-jobs or /c/... pages).
// Reads the job cards the page has already rendered; never clicks Apply.
(() => {
  const props = el => {
    let f = el[Object.keys(el).find(k => k.startsWith("__reactFiber"))];
    for (let i = 0; i < 16 && f; i++) { const p = f.memoizedProps || {}; if (p.jobData) return p; f = f.return; }
  };
  const seen = new Set();
  const rows = [...document.querySelectorAll('a[href*="/j/"]')]
    .map(a => ({ a, p: props(a) }))
    .filter(({ a, p }) => p && !seen.has(a.pathname) && seen.add(a.pathname))
    .map(({ a, p }) => {
      const d = p.jobData;
      const locs = (d.locations || []).map(l => (l && (l.name || l.city)) || l).filter(x => typeof x === "string");
      const remote = d.workFromHome ? ["Remote"] : [];
      const tags = (d.tags || []).map(t => (t && t.name) || t).filter(x => typeof x === "string");
      // Hirist titles often start with "<Company> - "; drop it when it matches the company's first word.
      const rawTitle = d.title || p.title || "";
      const company = p.companyName || (d.companyData && d.companyData.companyName) || "";
      const m = rawTitle.match(/^([^-]{2,40}?)\s+-\s+(.+)$/);
      const first = s => (s || "").trim().toLowerCase().replace(/[^a-z0-9]/g, "").slice(0, 4);
      const title = m && first(m[1]) && first(m[1]) === first(company) ? m[2] : rawTitle;
      return {
        url: "https://www.hirist.com" + a.pathname,
        company: company.trim(),
        title,
        location: [...(locs.length ? locs : [p.location || d.location || ""]), ...remote].filter(Boolean).join(", "),
        experience: d.min != null ? `${d.min} - ${d.max} yrs` : (p.experiance || ""),
        exp_min: d.min, exp_max: d.max,
        posted_at: d.createdTimeMs ? new Date(+d.createdTimeMs).toISOString().slice(0, 10) : null,
        compensation: !d.hideSal && d.maxSal ? `${d.minSal}-${d.maxSal} LPA` : null,
        description: tags.length ? "Skills: " + tags.join(", ") : null,
        source: "hirist",
      };
    });
  let out = document.getElementById("kb-out");
  if (!out) { out = document.createElement("article"); out.id = "kb-out"; document.body.prepend(out); }
  out.textContent = "KBJSON" + JSON.stringify(rows) + "KBEND";
  return rows.length;
})()
