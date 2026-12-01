// Any job page → KBJD text block, for ./kb set-jd. Keeps the header (title, company,
// experience) and the description; drops navigation. Run on the job's own page.
(() => {
  const old = document.getElementById("kb-out"); if (old) old.remove();
  const text = document.body.innerText;
  const i = text.search(/job description|about the role|about the job|responsibilities/i);
  const head = text.slice(Math.max(0, i - 600), i);
  let body = i >= 0 ? text.slice(i) : text;
  const end = body.search(/\n(all about us|similar jobs|jobs you might|people also viewed|looking for talent\?|benefits found in job post)(?!\w)/i);
  if (end > 0) body = body.slice(0, end);
  const applied = /\b(already applied|applied on|you applied|application sent)\b/i.test(text);
  const attempted = /apply attempted/i.test(text);  // Naukri: you clicked "apply on company site" before
  const a = document.createElement("article"); a.id = "kb-out";
  a.textContent = "KBJD" + JSON.stringify({url: location.href.split("?")[0], applied, attempted, text: (head + body).slice(0, 12000)}) + "KBEND";
  document.body.prepend(a);
  return (head + body).length + (applied ? " (page says applied)" : "");
})()
