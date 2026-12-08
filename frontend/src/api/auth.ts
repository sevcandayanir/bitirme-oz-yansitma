import { api } from './client'

export const CONSENTS = [
  {
    type: 'bilgilendirme',
    text: 'Bu sistemin bir psikolog veya terapist olmadığını, tanı ve tedavi sunmadığını ve acil durumlarda 112’yi aramam gerektiğini biliyorum.',
  },
  {
    type: 'veri_isleme',
    text: 'Yazdıklarımın yanıt üretmek amacıyla işlenmesine ve bir yapay zekâ hizmetine gönderilmesine açık rıza veriyorum. Hesabımı ve tüm verilerimi istediğim zaman silebilirim.',
  },
  { type: 'yas_beyani', text: '18 yaşından büyüğüm.' },
] as const

type Token = { access_token: string }

export async function register(nickname: string, password: string): Promise<string> {
  const body = { nickname, password, accepted_consents: CONSENTS.map((c) => c.type) }
  const result = await api<Token>('/auth/register', { method: 'POST', body: JSON.stringify(body) })
  return result.access_token
}

export async function login(nickname: string, password: string): Promise<string> {
  const result = await api<Token>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ nickname, password }),
  })
  return result.access_token
}
