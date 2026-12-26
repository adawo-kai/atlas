import { expect, test } from 'vitest'
import { readPoints } from './points'

const CITY = [74.4, 42.7, 74.8, 43.1]

test('a pasted list of places is read in the ways people write it', () => {
  const { points, bad } = readPoints('42.8556, 74.6325\n\n42.8254 74.5800 the corner of 5th street\r\n42,8957; 74,6188\n74.5047, 42.8649\n42.95,74.62', CITY)
  expect(bad).toEqual([])
  expect(points).toEqual([[74.6325, 42.8556], [74.58, 42.8254], [74.6188, 42.8957], [74.5047, 42.8649], [74.62, 42.95]])
})

test('a line that is not a place in the city is named by its number', () => {
  expect(readPoints('42.8556, 74.6325\nAnkara street 5\n55.7558, 37.6173\n42.85', CITY)).toEqual({ points: [[74.6325, 42.8556]], bad: [2, 3, 4] })
})
