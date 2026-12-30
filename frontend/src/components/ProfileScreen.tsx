import { useEffect, useRef, useState } from 'react'
import { Brand } from './Logo'
import { ProfileStep } from './ProfileStep'
import { Scene } from './Scene'
import {
  deleteAccount,
  EMPTY_PROFILE,
  getMemory,
  getProfile,
  getProfileText,
  saveMemory,
  saveProfile,
  STEPS,
  type Memory,
  type Profile,
  type ProfileText,
} from '../api/profile'

type Props = {
  // Kayıttan hemen sonra "tanışma" olarak, sonra sohbet ekranından "Profilim" olarak açılır.
  mode: 'onboarding' | 'edit'
  onDone: () => void
  onAccountDeleted: () => void
}

export function ProfileScreen({ mode, onDone, onAccountDeleted }: Props) {
  const [draft, setDraft] = useState<Profile>(EMPTY_PROFILE)
  const [saved, setSaved] = useState<Profile>(EMPTY_PROFILE)
  const [sections, setSections] = useState<ProfileText>([])
  // Açık soru adımı; null iken okunur profil görünür.
  const [step, setStep] = useState<number | null>(mode === 'onboarding' ? 0 : null)
  // Adımlar sırayla mı geziliyor, yoksa profilden tek bölüm mü düzeltiliyor?
  const [guided, setGuided] = useState(mode === 'onboarding')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [memory, setMemory] = useState<Memory>({ memory_opt_in: false, memory_summary: null })
  const [memoryNote, setMemoryNote] = useState<string | null>(null)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const deleteDialog = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    getProfile()
      .then((loaded) => {
        setDraft(loaded)
        setSaved(loaded)
      })
      .catch((err) => setError(err.message))
    getProfileText()
      .then(setSections)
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

  function openStep(next: number | null) {
    setError(null)
    setStep(next)
    window.scrollTo(0, 0)
  }

  async function persist(next: Profile) {
    setBusy(true)
    setError(null)
    try {
      const stored = await saveProfile(next)
      setDraft(stored)
      setSaved(stored)
      const text = await getProfileText()
      setSections(text)
      if (mode === 'onboarding' && text.length === 0) onDone() // hepsi atlandı
      else openStep(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Kaydedilemedi.')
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

  const errorNote = error && (
    <p className="error" role="alert">
      {error}
    </p>
  )

  if (step !== null) {
    const last = step === STEPS.length - 1
    return (
      <main className="page">
        <Scene shift={210} className="page-scene">
          <Brand />
          <h1>{guided ? 'Biraz tanışalım mı?' : 'Profilim'}</h1>
        </Scene>
        <p className="lead">
          Hepsi isteğe bağlı, istediğin soruyu boş bırakabilirsin. Yanıtların yalnızca seninle daha
          uygun konuşmak için kullanılır. Puan çıkmaz, tanı koymaz.
        </p>
        <section className="card">
          <ProfileStep
            key={step}
            step={STEPS[step]}
            progress={guided ? { current: step + 1, total: STEPS.length } : undefined}
            profile={draft}
            onChange={(key, value) => setDraft((prev) => ({ ...prev, [key]: value }))}
            onSubmit={() => (guided && !last ? openStep(step + 1) : persist(draft))}
          >
            {errorNote}
            <div className="actions">
              <button type="submit" className="primary" disabled={busy}>
                {!guided ? 'Kaydet' : last ? 'Profilimi göster' : 'Devam'}
              </button>
              {guided && step > 0 && (
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => openStep(step - 1)}
                >
                  Geri
                </button>
              )}
              {guided && !last && (
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => persist(draft)}
                >
                  Kalanları geç
                </button>
              )}
              {!guided && (
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => {
                    setDraft(saved)
                    openStep(null)
                  }}
                >
                  Vazgeç
                </button>
              )}
            </div>
          </ProfileStep>
        </section>
      </main>
    )
  }

  return (
    <main className="page">
      <Scene shift={210} className="page-scene">
        <Brand />
        <h1>{mode === 'onboarding' ? 'Senin profilin' : 'Profilim'}</h1>
      </Scene>
      <p className="lead">
        {sections.length > 0
          ? 'Bu profil yalnızca senin yanıtlarından oluşur. Yanlış gelen yeri düzeltebilir, istediğini silebilirsin.'
          : 'Henüz bir profilin yok. Birkaç kısa soruyla oluşturabilirsin, hepsi isteğe bağlı.'}
      </p>
      {errorNote}
      {sections.length > 0 && (
        <div className="profile-text">
          {STEPS.map(({ key, title }, index) => {
            const lines = sections.find((section) => section.key === key)?.lines
            return (
              <section key={key} aria-labelledby={`profile-${key}`}>
                <div>
                  <h2 id={`profile-${key}`}>{title}</h2>
                  {lines ? (
                    lines.map((line) => <p key={line}>{line}</p>)
                  ) : (
                    <p className="hint">Burayı boş bıraktın.</p>
                  )}
                </div>
                <button
                  type="button"
                  className="secondary"
                  aria-describedby={`profile-${key}`}
                  onClick={() => {
                    setGuided(false)
                    openStep(index)
                  }}
                >
                  {lines ? 'Düzelt' : 'Ekle'}
                </button>
              </section>
            )
          })}
        </div>
      )}
      <div className="actions">
        {sections.length === 0 && (
          <button
            type="button"
            className="primary"
            onClick={() => {
              setGuided(true)
              openStep(0)
            }}
          >
            Sorulara başla
          </button>
        )}
        <button
          type="button"
          className={sections.length > 0 ? 'primary' : 'secondary'}
          onClick={onDone}
        >
          {mode === 'onboarding' ? 'Sohbete başla' : 'Sohbete dön'}
        </button>
        {sections.length > 0 && (
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => persist(EMPTY_PROFILE)}
          >
            Profil bilgilerimi sil
          </button>
        )}
      </div>
      {mode === 'edit' && (
        <section className="card" aria-labelledby="memory-title">
          <h2 id="memory-title">Önceki sohbetlerden kısa not</h2>
          <p className="hint">
            İstersen yeni bir sohbet başlattığında önceki sohbetinden en fazla üç cümlelik kısa bir
            not çıkarılır; yeni sohbetin başında o konunun adı da anılır. Kriz, sağlık, travma ve isim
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
