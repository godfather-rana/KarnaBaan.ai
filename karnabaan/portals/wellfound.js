// Wellfound role/location results → KBJSON. Run on wellfound.com/role/... pages.
// Pass 1 (no descriptions, small): run as is. Pass 2: set window.KB_DESC_IDS = ["<id>", ...]
// (the ids ./kb need-jd prints for wellfound URLs) and run again to get only those descriptions.
(() => {
  const want = window.KB_DESC_IDS ? new Set(window.KB_DESC_IDS.map(String)) : null;
  const nd = document.getElementById("__NEXT_DATA__");
  const ap = nd && JSON.parse(nd.textContent).props.pageProps.apolloState.data;
  if (!ap) return "no __NEXT_DATA__ on this page";
  const rows = [];
  for (const s of Object.values(ap).filter(v => v.__typename === "StartupResult")) {
    for (const ref of s.highlightedJobListings || []) {
      const j = ap[ref.__ref];
      if (!j || (want && !want.has(String(j.id)))) continue;
      // Cheap pre-filter so the page text stays small; ./kb filter applies the real rules.
      if (/intern|front.?end|designer|product manager|sales|marketing|android|\bios\b|\bqa\b|analyst|junior|recruit/i.test(j.title)) continue;
      if (j.yearsExperienceMax != null && j.yearsExperienceMax < 4) continue;
      const remote = j.remote ? "Remote" + ((j.acceptedRemoteLocationNames || []).length ? " (" + j.acceptedRemoteLocationNames.join(", ") + ")" : "") : "";
      rows.push({
        url: `https://wellfound.com/jobs/${j.id}-${j.slug}`, company: s.name, title: j.title,
        location: [...(j.locationNames || []), remote].filter(Boolean).join("; "),
        exp_min: j.yearsExperienceMin ?? null, exp_max: j.yearsExperienceMax ?? null,
        posted_at: j.liveStartAt ? new Date(j.liveStartAt * 1000).toISOString().slice(0, 10) : null,
        company_size: s.companySize, compensation: j.compensation || "", description: want ? j.description || "" : "",
        source: "wellfound",
      });
    }
  }
  let a = document.getElementById("kb-out");
  if (!a) { a = document.createElement("article"); a.id = "kb-out"; document.body.prepend(a); }
  a.textContent = "KBJSON" + JSON.stringify(rows) + "KBEND";
  return rows.length;
})()
