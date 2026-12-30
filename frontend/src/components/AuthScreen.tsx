import { useState, type FormEvent } from 'react'
import { CONSENTS, login, register } from '../api/auth'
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

  const allAccepted = CONSENTS.every((c) => accepted.includes(c.type))
  const canSubmit = nickname && password && (mode === 'login' || allAccepted) && !busy

  const toggle = (type: string) =>
    setAccepted((prev) => (prev.includes(type) ? prev.filter((t) => t !== type) : [...prev, type]))

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const action = mode === 'register' ? register : login
      onAuthenticated(await action(nickname.trim(), password), mode === 'register')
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

          {mode === 'register' && (
            <fieldset className="consents">
              <legend>Devam etmek için lütfen okuyup onayla</legend>
              {CONSENTS.map((c) => (
                <label key={c.type} className="consent">
                  <input
                    type="checkbox"
                    checked={accepted.includes(c.type)}
                    onChange={() => toggle(c.type)}
                  />
                  <span>{c.text}</span>
                </label>
              ))}
            </fieldset>
          )}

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
