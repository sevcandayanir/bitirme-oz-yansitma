import { useEffect, useState, type FormEvent } from 'react'
import {
  consentGroups,
  getPrivacyInfo,
  login,
  privacyNotice,
  register,
  type PrivacyInfo,
} from '../api/auth'
import { Brand } from './Logo'
import { Scene } from './Scene'

type Props = {
  onAuthenticated: (token: string, isNewUser: boolean) => void
  accountDeleted: boolean // hesap az önce silindiyse bunu doğrulayan not gösterilir
}

export function AuthScreen({ onAuthenticated, accountDeleted }: Props) {
  const [mode, setMode] = useState<'login' | 'register'>('register')
  const [nickname, setNickname] = useState('')
  const [password, setPassword] = useState('')
  const [accepted, setAccepted] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const [privacy, setPrivacy] = useState<PrivacyInfo | null>(null)
  const [privacyFailed, setPrivacyFailed] = useState(false)

  useEffect(() => {
    getPrivacyInfo()
      .then(setPrivacy)
      .catch(() => setPrivacyFailed(true))
  }, [])

  // Metin yüklenmeden onay alınmaz: kişi okumadığı bir metni kabul etmiş olmasın.
  const groups = privacy ? consentGroups(privacy) : []
  const allAccepted =
    privacy !== null && groups.every((g) => g.items.every((c) => accepted.includes(c.type)))
  const canSubmit = nickname && password && (mode === 'login' || allAccepted) && !busy

  const toggle = (type: string) =>
    setAccepted((prev) => (prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type]))

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const name = nickname.trim()
      const token =
        mode === 'register' ? await register(name, password, accepted) : await login(name, password)
      onAuthenticated(token, mode === 'register')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Bir hata oluştu.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="auth">
      <Scene className="auth-scene">
        <Brand size={44} />
        <h1 lang="en">Let's make sense of it.</h1>
        <p>
          Düşüncelerini ve duygularını doğru sorularla keşfetmene yardımcı olan bir yapay zekâ
          asistanı.
        </p>
      </Scene>

      <div className="auth-panel">
        {accountDeleted && (
          <p className="deleted-note" role="status">
            Hesabın ve tüm verilerin silindi.
          </p>
        )}
        <h2 className="subhead">Sen anlat, birlikte anlamlandıralım.</h2>
        <p className="lead">
          Gerçek adını paylaşmana gerek yok. Kendine bir takma ad seçmen yeterli.
        </p>

        <div className="tabs" role="tablist">
          <button role="tab" aria-selected={mode === 'register'} onClick={() => setMode('register')}>
            Kayıt ol
          </button>
          <button role="tab" aria-selected={mode === 'login'} onClick={() => setMode('login')}>
            Giriş yap
          </button>
        </div>

        <form onSubmit={submit}>
          <label>
            Takma ad
            <input
              value={nickname}
              onChange={(e) => setNickname(e.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label>
            Parola {mode === 'register' && <span className="hint">(en az 8 karakter)</span>}
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === 'register' ? 'new-password' : 'current-password'}
              required
            />
          </label>

          {mode === 'register' && privacyFailed && (
            <p className="error" role="alert">
              Aydınlatma metni yüklenemedi, bu yüzden şu an kayıt olunamıyor. Sayfayı yenile.
            </p>
          )}
          {mode === 'register' &&
            privacy &&
            groups.map((group) => (
              <fieldset key={group.title} className="consents">
                <legend>{group.title}</legend>
                {group.showsNotice && (
                  <dl className="privacy-notice" tabIndex={0} aria-label="Aydınlatma metni">
                    {privacyNotice(privacy).map((part) => (
                      <div key={part.title}>
                        <dt>{part.title}</dt>
                        <dd>{part.text}</dd>
                      </div>
                    ))}
                  </dl>
                )}
                {group.items.map((c) => (
                  <label key={c.type} className="consent">
                    <input
                      type="checkbox"
                      checked={accepted.includes(c.type)}
                      onChange={() => toggle(c.type)}
                    />
                    <span>{c.text}</span>
                  </label>
                ))}
                {group.note && <p className="hint">{group.note}</p>}
              </fieldset>
            ))}

          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="primary" disabled={!canSubmit}>
            {busy ? 'Bekleyin…' : mode === 'register' ? 'Kayıt ol' : 'Giriş yap'}
          </button>
        </form>
      </div>
    </main>
  )
}
