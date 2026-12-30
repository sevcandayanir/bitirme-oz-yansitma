import { useEffect, useRef, useState, type FormEvent } from 'react'
import { IntroTest, TestSummary } from './IntroTest'
import { Brand } from './Logo'
import { Scene } from './Scene'
import {
  AGE_RANGES,
  deleteAccount,
  EMPTY_PROFILE,
  EMPTY_TEST,
  getMemory,
  getProfile,
  hasAnswers,
  saveMemory,
  saveProfile,
  type Memory,
  type Profile,
  type TestAnswers,
} from '../api/profile'

type Props = {
  // Kayıttan hemen sonra "tanışma" olarak, sonra sohbet ekranından "Profilim" olarak açılır.
  mode: 'onboarding' | 'edit'
  onDone: () => void
  onAccountDeleted: () => void
}

type TextField = Exclude<
  keyof Profile,
  'age_range' | 'preferred_style' | 'has_trusted_person' | keyof TestAnswers
>

export function ProfileScreen({ mode, onDone, onAccountDeleted }: Props) {
  const [profile, setProfile] = useState<Profile>(EMPTY_PROFILE)
  // Sunucuda kayıtlı hâl: test kaydedilirken formdaki kaydedilmemiş yazılar gönderilmez.
  const [saved, setSaved] = useState<Profile>(EMPTY_PROFILE)
  // Tanışmada form ve test ayrı adımlardır; Profilim'de test kendi bölümünde açılır.
  const [step, setStep] = useState<'form' | 'test' | 'summary'>('form')
  const [testError, setTestError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [memory, setMemory] = useState<Memory>({ memory_opt_in: false, memory_summary: null })
  const [memoryNote, setMemoryNote] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const deleteDialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    getProfile()
      .then((loaded) => {
        setProfile(loaded)
        setSaved(loaded)
      })
      .catch((err) => setError(err.message))
    getMemory()
      .then(setMemory)
      .catch((err) => setError(err.message))
  }, [])

  async function persistMemory(next: Memory) {
    setBusy(true)
    setError(null)
    try {
      setMemory(await saveMemory(next))
      setMemoryNote('Kaydedildi.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Kaydedilemedi.')
    } finally {
      setBusy(false)
    }
  }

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
      const stored = await saveProfile(next)
      setProfile(stored)
      setSaved(stored)
      if (mode === 'onboarding') openTest()
      else onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Kaydedilemedi.')
    } finally {
      setBusy(false)
    }
  }

  function openTest() {
    setTestError(null)
    setStep('test')
    if (mode === 'onboarding') window.scrollTo(0, 0)
  }

  async function persistTest(answers: TestAnswers) {
    if (mode === 'onboarding' && !hasAnswers(answers)) return onDone() // hepsi atlandı
    setBusy(true)
    setTestError(null)
    try {
      setSaved(await saveProfile({ ...saved, ...answers }))
      setProfile((prev) => ({ ...prev, ...answers }))
      setStep(mode === 'onboarding' ? 'summary' : 'form')
    } catch (err) {
      setTestError(err instanceof Error ? err.message : 'Kaydedilemedi.')
    } finally {
      setBusy(false)
    }
  }

  async function removeAccount() {
    setBusy(true)
    setDeleteError(null)
    try {
      await deleteAccount()
      onAccountDeleted()
    } catch (err) {
      setDeleteError(err instanceof Error ? err.message : 'Hesap silinemedi.')
      setBusy(false)
    }
  }

  const submit = (event: FormEvent) => {
    event.preventDefault()
    persist(profile)
  }

  const test = (
    <>
      <IntroTest
        initial={saved}
        busy={busy}
        onFinish={persistTest}
        onCancel={mode === 'onboarding' ? onDone : () => setStep('form')}
        cancelLabel={mode === 'onboarding' ? 'Testi geç' : 'Vazgeç'}
      />
      {testError && (
        <p className="error" role="alert">
          {testError}
        </p>
      )}
    </>
  )

  if (mode === 'onboarding' && step !== 'form') {
    return (
      <main className="page">
        <Scene shift={210} className="page-scene">
          <Brand />
          <h1>{step === 'test' ? 'Beş kısa soru' : 'Teşekkürler'}</h1>
        </Scene>
        <p className="lead">
          {step === 'test'
            ? 'Doğru ya da yanlış yanıt yok, puan da çıkmaz. İstediğin soruyu atlayabilirsin.'
            : 'Seçtiklerin bunlar. Profilim sayfasından istediğin zaman değiştirebilir ya da silebilirsin.'}
        </p>
        {step === 'test' ? (
          <section className="card">{test}</section>
        ) : (
          <section className="card">
            <TestSummary answers={saved} />
            <div className="actions">
              <button type="button" className="primary" onClick={onDone}>
                Sohbete başla
              </button>
            </div>
          </section>
        )}
      </main>
    )
  }

  return (
    <main className="page">
      <Scene shift={210} className="page-scene">
        <Brand />
        <h1>{mode === 'onboarding' ? 'Biraz tanışalım mı?' : 'Profilim'}</h1>
      </Scene>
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
            <label key={value} className="choice">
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
            <label key={value} className="choice">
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
        <div className="pair">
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
        </div>
        {text('education_occupation', 'Eğitim ya da meslek', 'Örn. üniversite öğrencisi')}
        {text('life_conditions', 'Yaşam koşulları', 'Örn. ailemle yaşıyorum', true)}
        {text('important_events', 'Son dönemde önemli bir olay', 'Paylaşmak istersen.', true)}
        {error && <p className="error">{error}</p>}
        <div className="actions">
          <button type="submit" className="primary" disabled={busy}>
            Kaydet
          </button>
          {mode === 'onboarding' ? (
            <button type="button" className="secondary" onClick={openTest}>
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
      {mode === 'edit' && (
        <section className="card" aria-labelledby="test-title">
          <h2 id="test-title">Kısa tanışma testi</h2>
          {step === 'test' ? (
            test
          ) : (
            <>
              <p className="hint">
                Beş kısa soru. Puan ya da sonuç çıkmaz, tanı koymaz. Yanıtların yalnızca seninle
                daha uygun konuşmak için kullanılır.
              </p>
              {hasAnswers(saved) && <TestSummary answers={saved} />}
              {testError && (
                <p className="error" role="alert">
                  {testError}
                </p>
              )}
              <div className="actions">
                <button type="button" className="primary" disabled={busy} onClick={openTest}>
                  {hasAnswers(saved) ? 'Yeniden yanıtla' : 'Teste başla'}
                </button>
                {hasAnswers(saved) && (
                  <button
                    type="button"
                    className="secondary"
                    disabled={busy}
                    onClick={() => persistTest(EMPTY_TEST)}
                  >
                    Test yanıtlarımı sil
                  </button>
                )}
              </div>
            </>
          )}
        </section>
      )}
      {mode === 'edit' && (
        <section className="card" aria-labelledby="memory-title">
          <h2 id="memory-title">Önceki sohbetlerden kısa not</h2>
          <p className="hint">
            İstersen yeni bir sohbet başlattığında önceki sohbetinden en fazla üç cümlelik kısa bir
            not çıkarılır, böylece seni daha iyi takip edebilirim. Kriz, sağlık, travma ve isim
            bilgileri nota girmez. Varsayılan olarak kapalıdır. Notu buradan görebilir,
            düzeltebilir ya da silebilirsin. Kapatırsan not silinir.
          </p>
          <label className="consent switch">
            <input
              type="checkbox"
              checked={memory.memory_opt_in}
              onChange={(e) => persistMemory({ ...memory, memory_opt_in: e.target.checked })}
              disabled={busy}
            />
            Sohbetlerimden kısa bir not tutulsun
          </label>
          {memory.memory_opt_in && (
            <>
              <label>
                Not
                <textarea
                  rows={3}
                  maxLength={800}
                  value={memory.memory_summary ?? ''}
                  onChange={(e) => setMemory({ ...memory, memory_summary: e.target.value || null })}
                  placeholder="Henüz not yok."
                />
              </label>
              <div className="actions">
                <button
                  type="button"
                  className="primary"
                  disabled={busy}
                  onClick={() => persistMemory(memory)}
                >
                  Notu kaydet
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => persistMemory({ ...memory, memory_summary: null })}
                >
                  Notu sil
                </button>
              </div>
            </>
          )}
          {memoryNote && <p className="hint">{memoryNote}</p>}
        </section>
      )}
      {mode === 'edit' && (
        <section className="delete-account" aria-labelledby="delete-title">
          <h2 id="delete-title">Hesabımı sil</h2>
          <p className="hint">
            Hesabın, profilin, sohbetlerin ve tutulan notlar kalıcı olarak silinir. Bu işlem geri
            alınamaz.
          </p>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => {
              setDeleteError(null)
              deleteDialog.current?.showModal()
            }}
          >
            Hesabımı sil
          </button>
          <dialog ref={deleteDialog} className="confirm" aria-labelledby="delete-confirm">
            <h2 id="delete-confirm">Hesabın ve tüm verilerin kalıcı olarak silinsin mi?</h2>
            <p>Sohbetlerin ve profilin geri getirilemez.</p>
            {deleteError && (
              <p className="error" role="alert">
                {deleteError}
              </p>
            )}
            <div className="actions">
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => deleteDialog.current?.close()}
              >
                Vazgeç
              </button>
              <button type="button" className="danger" disabled={busy} onClick={removeAccount}>
                {busy ? 'Siliniyor…' : 'Evet, hesabımı sil'}
              </button>
            </div>
          </dialog>
        </section>
      )}
    </main>
  )
}
