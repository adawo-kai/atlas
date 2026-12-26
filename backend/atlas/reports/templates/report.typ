#let d = json(bytes(sys.inputs.data))
#let maps = json(bytes(sys.inputs.maps))
#let w = d.w
#let ink = rgb("#131416")
#let muted = rgb("#5d5f60")
#let rule = rgb("#e1e4e6")
#set document(title: d.title)
#set page(paper: "a4", margin: (x: 20mm, top: 20mm, bottom: 22mm), footer: context [
  #set text(8pt, fill: muted)
  #d.title #h(1fr) #counter(page).display("1 / 1", both: true)
])
#set text(font: "IBM Plex Sans", size: 9.5pt, fill: ink, lang: d.lang)
#set par(leading: 0.62em)
#show heading.where(level: 1): it => block(above: 22pt, below: 5pt, sticky: true, text(15pt, weight: 600, it.body))
#show heading.where(level: 2): it => block(above: 14pt, below: 6pt, sticky: true, text(9.5pt, weight: 600, it.body))
#let small(body) = text(8.2pt, fill: muted, body)
#let rows-table(cols, header, rows) = table(
  // Many figures share the width evenly, otherwise they would leave nothing for the names.
  columns: if cols.len() > 4 and cols.filter(n => n).len() == cols.len() - 1 { cols.enumerate().map(((i, n)) => if not n { 1.7fr } else if i == 0 { auto } else { 1fr }) } else { cols.map(n => if n { auto } else { 1fr }) },
  align: (x, y) => if cols.at(x) { right } else { left },
  stroke: (x, y) => (bottom: 0.5pt + rule),
  inset: (x: 5pt, y: 4.2pt),
  ..(if header != none { (table.header(..header.map(h => small(h))),) } else { () }),
  ..rows.flatten().map(c => [#c]),
)
#text(21pt, weight: 600)[#par(leading: 0.45em)[#d.title]]
#v(2pt)
#small[#d.workspace. #w.area: #d.area, #d.area_size. #w.generated: #d.generated]
#if d.scenario != none {
  block(fill: rgb("#fffbeb"), inset: 9pt, radius: 4pt, width: 100%, text(fill: rgb("#92400e"))[*#w.scenario: #d.scenario_text.* #w.hypothetical])
}
#v(6pt)
#for s in d.summary { block(above: 0pt, below: 0pt, width: 100%, inset: (y: 6pt), stroke: (top: 0.5pt + rule), text(11pt, s)) }
#for (i, s) in d.sections.enumerate() {
  heading(level: 1, s.title)
  block(sticky: true, above: 5pt, below: 7pt, text(fill: muted, s.question))
  if s.map != none {
    block(breakable: false, {
      block(stroke: 0.5pt + rule, radius: 3pt, clip: true, image(bytes(maps.at(str(i))), format: "svg", width: 100%))
      small({
        s.map.title
        h(8pt)
        for l in s.map.legend { box({ box(width: 7pt, height: 7pt, fill: rgb(l.at(0)), stroke: 0.3pt + rule, baseline: 0.5pt); h(3pt); text(fill: ink, l.at(1)); h(9pt) }); " " }
      })
    })
  }
  heading(level: 2, w.indicator)
  rows-table((false, true), none, s.metrics.map(m => (if m.kind != "" { m.label + " (" + m.kind + ")" } else { m.label }, m.value)))
  for c in s.charts {
    block(breakable: false, above: 14pt, {
      block(below: 6pt, text(9.5pt, weight: 600, c.title))
      grid(columns: (32%, 1fr, auto), column-gutter: 8pt, row-gutter: 5pt, align: (left + horizon, left + horizon, right + horizon),
        ..c.rows.map(r => (small(r.label), rect(width: calc.max(r.share, 0.4) * 1%, height: 7pt, fill: rgb("#1b6c80")), text(8.2pt, r.text))).flatten())
    })
  }
  for t in s.tables {
    if t.title != none { heading(level: 2, t.title) } else { v(6pt) }
    rows-table(t.columns.map(c => c.number), t.columns.map(c => c.label), t.rows)
  }
  heading(level: 2, w.method)
  [#s.method ]
  small("(" + w.version + " " + s.method_version + ")")
  if s.assumptions.len() > 0 { parbreak(); small(w.assumptions + ": " + s.assumptions.join("; ") + ".") }
  if s.completeness.len() > 0 { parbreak(); small(w.completeness + ": " + s.completeness.join("; ") + ".") }
}
#heading(level: 1, w.limitations)
#for l in d.limitations { list.item([#l]) }
#for l in d.skipped { list.item([#w.skipped: #l]) }
#heading(level: 1, w.sources)
#rows-table((false, false, true, false, true), (w.dataset, w.provider, w.date, w.license, w.objects),
  d.sources.map(s => (s.name + ", " + w.version + " " + str(s.version) + if s.synthetic { " (" + w.synthetic + ")" } else { "" }, s.provider, s.date, s.license, s.objects)))
#v(4pt)
#small(w.made_with)
