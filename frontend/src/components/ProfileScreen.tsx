import { useEffect, useState, type FormEvent } from 'react'
import { Brand } from './Logo'
import { AGE_RANGES, EMPTY_PROFILE, getProfile, saveProfile, type Profile } from '../api/profile'

type Props = {
  // Kayıttan hemen sonra "tanışma" olarak, sonra sohbet ekranından "Profilim" olarak açılır.
  mode: 'onboarding' | 'edit'
  onDone: () => void
}

type TextField = Exclude<keyof Profile, 'age_range' | 'preferred_style' | 'has_trusted_person'>

export function ProfileScreen({ mode, onDone }: Props) {
  const [profile, setProfile] = useState<Profile>(EMPTY_PROFILE)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    getProfile()
      .then(setProfile)
      .catch((err) => setError(err.message))
  }, [])

  const set = <K extends keyof Profile>(key: K, value: Profile[K]) =>
    setProfile((prev) => ({ ...prev, [key]: value || null }))

  const text = (key: TextField, label: string, hint: string, long = false) => (
    <label>
      {label}
      <span className="hint">{hint}</span>
      {long ? (
        <textarea rows={2} value={profile[key] ?? ''} onChange={(e) => set(key, e.target.value)} />
      ) : (
        <input value={profile[key] ?? ''} onChange={(e) => set(key, e.target.value)} />
      )}
    </label>
  )

  async function persist(next: Profile) {
    setBusy(true)
    setError(null)
    try {
      setProfile(await saveProfile(next))
      onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Kaydedilemedi.')
    } finally {
      setBusy(false)
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    persist(profile)
  }

  return (
    <main className="page">
      <Brand />
      <h1>{mode === 'onboarding' ? 'Biraz tanışalım mı?' : 'Profilim'}</h1>
      <p className="lead">
        Hepsi isteğe bağlı. Paylaştıkların yalnızca yanıtları sana daha uygun hâle getirmek için
        kullanılır; tanı koymak için değil. İstediğin zaman değiştirebilir ya da silebilirsin.
      </p>
      <form className="card" onSubmit={submit}>
        {text('stated_concerns', 'Seni buraya ne getirdi?', 'Birkaç kelime yeterli.', true)}
        {text('goals', 'Buradan ne ummak istersin?', 'Örn. kendimi daha iyi anlamak', true)}
        <fieldset className="choices">
          <legend>Konuşurken sana ne daha iyi gelir?</legend>
          {(
            [
              ['dinleme', 'Daha çok dinlenmek'],
              ['soru', 'Düşündüren sorular'],
              ['karisik', 'İkisi de'],
            ] as const
          ).map(([value, label]) => (
            <label key={value} className="consent">
              <input
                type="radio"
                name="style"
                checked={profile.preferred_style === value}
                onChange={() => set('preferred_style', value)}
              />
              {label}
            </label>
          ))}
        </fieldset>
        <fieldset className="choices">
          <legend>Hayatında zor anlarda güvendiğin biri var mı?</legend>
          {(
            [
              ['evet', 'Evet'],
              ['hayir', 'Hayır'],
              ['emin_degilim', 'Emin değilim'],
            ] as const
          ).map(([value, label]) => (
            <label key={value} className="consent">
              <input
                type="radio"
                name="trusted"
                checked={profile.has_trusted_person === value}
                onChange={() => set('has_trusted_person', value)}
              />
              {label}
            </label>
          ))}
        </fieldset>
        <label>
          Yaş aralığı
          <select
            value={profile.age_range ?? ''}
            onChange={(e) => set('age_range', e.target.value)}
          >
            <option value="">Belirtmek istemiyorum</option>
            {AGE_RANGES.map((range) => (
              <option key={range}>{range}</option>
            ))}
          </select>
        </label>
        {text('marital_status', 'Medeni durum', 'Örn. bekâr, evli, ilişkisi var')}
        {text('education_occupation', 'Eğitim ya da meslek', 'Örn. üniversite öğrencisi')}
        {text('life_conditions', 'Yaşam koşulları', 'Örn. ailemle yaşıyorum', true)}
        {text('important_events', 'Son dönemde önemli bir olay', 'Paylaşmak istersen.', true)}
        {error && <p className="error">{error}</p>}
        <div className="actions">
          <button type="submit" className="primary" disabled={busy}>
            Kaydet
          </button>
          {mode === 'onboarding' ? (
            <button type="button" className="secondary" onClick={onDone}>
              Şimdilik atla
            </button>
          ) : (
            <>
              <button type="button" className="secondary" onClick={onDone}>
                Vazgeç
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => persist(EMPTY_PROFILE)}
              >
                Profil bilgilerimi sil
              </button>
            </>
          )}
        </div>
      </form>
    </main>
  )
}
