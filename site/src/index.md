---
title: Story
toc: false
---

```js
const profile = await FileAttachment("data/year_profile.json").json();
const eras = await FileAttachment("data/eras.json").json();
const eraArtists = await FileAttachment("data/era_artist.json").json();
const parentYear = await FileAttachment("data/parent_year.json").json();
const archetypes = await FileAttachment("data/session_archetype.json").json();
const insights = (await FileAttachment("data/insights.json").json()).sort((a, b) => a.rank - b.rank);

const firstYear = d3.min(profile, (d) => d.year);
const lastYear = d3.max(profile, (d) => d.year);
const totalPlays = d3.sum(profile, (d) => d.plays);
const totalHours = d3.sum(profile, (d) => d.listen_hours);
const span = (lastYear - firstYear + 1);
const eraLabel = (e) => `${e.start_year}–${e.end_year}`;
const pct = (v) => `${Math.round(v * 100)}%`;
const genreOrder = d3.groupSort(parentYear, (v) => -d3.sum(v, (d) => d.plays_weighted), (d) => d.parent_genre);
const archetypeOrder = ["Deep dive", "Marathon", "Crate digging", "Night owl", "Quick hit", "Steady set"];
```

# ${span} years of listening

<p class="lede">From ${firstYear} to ${lastYear}: ${totalPlays.toLocaleString()} plays and ${Math.round(totalHours).toLocaleString()} hours, which fall into ${eras.length} eras. Everything below comes from your own history, and each fact is measured against your own typical year.</p>

## What stands out

```js
const headline = insights.slice(0, 6);
```

<div class="grid grid-cols-3">
${headline.map((d) => html`<div class="card">
  <div class="kicker">${d.year ?? "All years"} · ${kindLabel(d.kind)}</div>
  <p class="fact">${d.headline}</p>
  ${d.body ? html`<p class="muted">${d.body}</p>` : ""}
</div>`)}
</div>

```js
function kindLabel(kind) {
  if (kind.startsWith("year_")) return "year outlier";
  return {binge: "binge", staple: "staple", comeback: "comeback", anthem: "anthem", era_shift: "turning point",
          era_artist: "era signature", genre_surge: "genre surge", archetype_peak: "session habit"}[kind] ?? kind;
}
```

## Your eras

Years are grouped where your mix of styles stays similar, and a new era starts where it changes. The lines mark each turn.

```js
Plot.plot({
  height: 340,
  marginLeft: 44,
  x: {label: null, tickFormat: "d"},
  y: {label: "Share of listening", tickFormat: "%", domain: [0, 1]},
  color: {legend: true, domain: genreOrder, scheme: "tableau10"},
  marks: [
    Plot.areaY(parentYear, {x: "year", y: "share", fill: "parent_genre", order: genreOrder, curve: "monotone-x", tip: true,
      title: (d) => `${d.year}\n${d.parent_genre}: ${pct(d.share)}`}),
    Plot.ruleX(eras.slice(1), {x: (d) => d.start_year - 0.5, stroke: "currentColor", strokeWidth: 1.5, strokeDasharray: "4,3"}),
    Plot.text(eras, {x: (d) => (d.start_year + d.end_year) / 2, y: 1, dy: -6, text: eraLabel, frameAnchor: "top",
      fill: "currentColor", fontWeight: 600})
  ]
})
```

<div class="eras">
${eras.map((e) => html`<div class="card era">
  <h3>${eraLabel(e)}</h3>
  <p><strong>${e.top_parent_genre}</strong> led with ${pct(e.top_parent_share)} of your listening.
  ${e.signature_style ? html`The style that sets it apart is <strong>${e.signature_style}</strong>, at ${e.signature_lift}× its usual share.` : ""}</p>
  <p>Most played: ${eraArtists.filter((a) => a.era === e.era).sort((a, b) => a.rank - b.rank).map((a) => a.artist).join(", ")}.
  ${e.signature_artist ? html`Signature artist: <strong>${e.signature_artist}</strong> (${e.signature_artist_lift}× their usual share).` : ""}</p>
  ${e.shift_from_previous != null ? html`<p class="muted">${pct(e.shift_from_previous)} of your genre mix changed from the era before.</p>` : ""}
  <p class="muted">${e.years} years · ${e.plays.toLocaleString()} plays · ${Math.round(e.listen_hours).toLocaleString()} hours</p>
</div>`)}
</div>

## How varied each year was

The effective number of artists is how many equally loved artists would give the same variety. A higher number means a more spread-out year. Hollow points are partial years.

```js
Plot.plot({
  height: 260,
  marginLeft: 44,
  x: {label: null, tickFormat: "d"},
  y: {label: "Effective artists", grid: true, zero: true},
  marks: [
    Plot.lineY(profile, {x: "year", y: "effective_artists", stroke: "currentColor", strokeOpacity: 0.5}),
    Plot.dot(profile, {x: "year", y: "effective_artists", r: 4, stroke: "currentColor",
      fill: (d) => (d.partial_year ? "none" : "currentColor"),
      tip: true, title: (d) => `${d.year}${d.partial_year ? " (partial year)" : ""}\n${Math.round(d.effective_artists)} effective artists\ntop 10 artists: ${pct(d.top10_share)} of plays\nnew artists: ${pct(d.new_artist_share)}\ntop artist: ${d.top_artist}`}),
    Plot.ruleY([0])
  ]
})
```

```js
Inputs.table(profile.slice().sort((a, b) => b.year - a.year).map((d) => ({
  year: d.partial_year ? `${d.year} (partial)` : String(d.year),
  "plays a day": d.plays_per_day,
  "effective artists": Math.round(d.effective_artists),
  "top 10 share": pct(d.top10_share),
  "new artists": pct(d.new_artist_share),
  "top artist": d.top_artist,
  "top style": d.top_style
})), {rows: 10})
```

## Kinds of listening sessions

Each session, a run of plays with gaps under 20 minutes, gets the first label that fits:

- **Deep dive:** 5 or more plays, with one artist taking 60% or more.
- **Marathon:** an hour or longer and 15 or more plays.
- **Crate digging:** half or more of the tracks skipped.
- **Night owl:** starts between midnight and 5 am.
- **Quick hit:** 1 to 3 plays.
- **Steady set:** everything else.

```js
Plot.plot({
  height: 300,
  marginLeft: 44,
  x: {label: null, tickFormat: "d"},
  y: {label: "Share of sessions", tickFormat: "%"},
  color: {legend: true, domain: archetypeOrder, scheme: "set2"},
  marks: [
    Plot.barY(archetypes, {x: "year", y: "session_share", fill: "archetype", order: archetypeOrder, tip: true,
      title: (d) => `${d.year}\n${d.archetype}: ${pct(d.session_share)} of sessions (${d.sessions})`}),
    Plot.ruleY([0])
  ]
})
```

## More things your history shows

<ol class="facts" start="7">
${insights.slice(6, 30).map((d) => html`<li>${d.headline}${d.body ? html` <span class="muted">${d.body}</span>` : ""}</li>`)}
</ol>

The year-by-year numbers are on the [Overview](./overview), and each chapter goes deeper: [Artists](./artists), [Songs](./songs), [Genres](./genres), [Habits](./habits), [Places](./places) and the [Explorer](./explorer).

<style>
.lede { font-size: 1.15rem; max-width: 46rem; }
.kicker { font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--theme-foreground-muted); }
.fact { font-size: 1.05rem; font-weight: 600; margin: 0.4rem 0; }
.muted { color: var(--theme-foreground-muted); font-size: 0.9rem; }
.eras { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 1rem; margin: 1rem 0; }
.era h3 { margin-top: 0; }
.facts li { margin: 0.35rem 0; max-width: 46rem; }
</style>
