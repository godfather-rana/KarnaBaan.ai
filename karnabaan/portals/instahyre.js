// Instahyre matched opportunities → KBJSON. Run on instahyre.com/candidate/opportunities/.
(() => {
  const cards = [...document.querySelectorAll('[ng-repeat^="opp in opportunities"]')];
  const rows = cards.map(c => angular.element(c).scope().opp).filter(Boolean).map(o => ({
    url: "https://www.instahyre.com" + o.job.opportunity_url, company: o.employer.company_name,
    title: o.job.title, location: o.job.locations || "", company_size: o.employer.employee_count,
    portal_status: o.interview_status, may_know: (o.may_know || []).length,
    skills: (o.job.keywords || []).map(k => k.name || k).slice(0, 15), source: "instahyre",
  }));
  let a = document.getElementById("kb-out");
  if (!a) { a = document.createElement("article"); a.id = "kb-out"; document.body.prepend(a); }
  a.textContent = "KBJSON" + JSON.stringify(rows) + "KBEND";
  return rows.length;
})()
