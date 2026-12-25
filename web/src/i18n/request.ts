import { cookies, headers } from 'next/headers'
import { getRequestConfig } from 'next-intl/server'
import { messagesFor, type Locale } from './strings'

export default getRequestConfig(async () => {
  const chosen = (await cookies()).get('locale')?.value
  // Without a choice: Russian for browsers that ask for it first, English for everyone else.
  const locale: Locale = chosen === 'ru' || chosen === 'en' ? chosen : /^ru\b/i.test((await headers()).get('accept-language') ?? '') ? 'ru' : 'en'
  return { locale, messages: messagesFor(locale), timeZone: 'UTC' }
})
