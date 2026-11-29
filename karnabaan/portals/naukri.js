// Naukri search results → KBJSON. Run on a naukri.com search page.
(() => {
  const jobData = el => {
    let f = el[Object.keys(el).find(k => k.startsWith("__reactFiber"))];
    for (let i = 0; i < 12 && f; i++) { const d = (f.memoizedProps || {}).jobData; if (d) return d; f = f.return; }
  };
  const ph = (d, t) => ((d.placeholders || []).find(p => p.type === t) || {}).label || "";
  const seen = new Set();
  const rows = [...document.querySelectorAll("div.cursor-pointer, article.jobTuple, .srp-jobtuple-wrapper")]
    .map(jobData).filter(d => d && d.jdURL && !seen.has(d.jobId) && seen.add(d.jobId))
    .map(d => ({
      url: "https://www.naukri.com" + d.jdURL, company: d.companyName, title: d.title,
      location: ph(d, "location"), experience: ph(d, "experience") || d.experienceText || "",
      exp_min: d.minimumExperience, exp_max: d.maximumExperience,
      posted_at: d.createdDate ? new Date(+d.createdDate).toISOString().slice(0, 10) : null,
      staffing: !!d.consultant, external_apply: !!d.companyApplyJob, source: "naukri",
    }));
  let a = document.getElementById("kb-out");
  if (!a) { a = document.createElement("article"); a.id = "kb-out"; document.body.prepend(a); }
  a.textContent = "KBJSON" + JSON.stringify(rows) + "KBEND";
  return rows.length;
})()
