/** Only an address inside this site: `//host` and `/\host` would leave it. */
export const safeNext = (value: string | null) => (value && /^\/(?![/\\])[\w\-/?=&%.]*$/.test(value) ? value : '/w')
