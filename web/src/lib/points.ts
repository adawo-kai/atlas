export interface Points { points: [number, number][]; bad: number[] }

/** A pasted list of places, one in a line, as maps copy them: "42.8556, 74.6325". Longitude first is understood when only that lies in the city.
 *  Gives [longitude, latitude] and the numbers of the lines that are not a place in this city. */
export function readPoints(text: string, [west, south, east, north]: readonly number[]): Points {
  const inside = (lon: number, lat: number) => lon >= west && lon <= east && lat >= south && lat <= north
  const out: Points = { points: [], bad: [] }
  text.split(/\r?\n/).forEach((line, i) => {
    if (!line.trim()) return
    const [a, b] = (line.match(/-?\d+[.,]\d+/g) ?? []).map((x) => Number(x.replace(',', '.')))
    if (b !== undefined && inside(b, a)) out.points.push([b, a])
    else if (b !== undefined && inside(a, b)) out.points.push([a, b])
    else out.bad.push(i + 1)
  })
  return out
}
