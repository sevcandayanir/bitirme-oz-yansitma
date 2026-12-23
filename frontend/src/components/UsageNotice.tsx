import { useState } from 'react'
import type { Usage } from '../api/chat'

const renewal = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString('tr-TR', { weekday: 'long', hour: '2-digit', minute: '2-digit' })
    : null

// Günlük sohbet hakkının göstergesi: kalan süre, mola önerisi, son bölüm uyarısı ve kapanış.
// inSafetyFlow: son yanıt kriz akışındansa "hakkın doldu" denmez; kişi yazmayı bırakmasın.
export function UsageNotice({ usage, inSafetyFlow }: { usage: Usage; inSafetyFlow: boolean }) {
  // Mola notu kapatıldıysa hangi 24 saatlik dönem için kapatıldığı tutulur; yeni dönemde yine çıkar.
  const [dismissedFor, setDismissedFor] = useState<string | null>(null)
  const renews = renewal(usage.renews_at)

  if (usage.state === 'kapali') return null

  if (inSafetyFlow) {
    return usage.state === 'doldu' ? (
      <p className="usage highlight" role="status">
        Günlük süre şu an seni durdurmaz, yazmaya devam edebilirsin.
      </p>
    ) : null
  }

  if (usage.state === 'doldu') {
    return (
      <p className="usage highlight" role="status">
        Bugünlük sohbet hakkın doldu.{renews && ` Yenilenme: ${renews}.`}
      </p>
    )
  }

  if (usage.state === 'son_bolum') {
    return (
      <p className="usage highlight" role="status">
        Bugünkü sohbetin sonuna yaklaşıyoruz: en fazla {usage.remaining_minutes} dakika ve{' '}
        {usage.remaining_messages} mesaj kaldı.
      </p>
    )
  }

  if (usage.state === 'mola' && dismissedFor !== usage.renews_at) {
    return (
      <div className="usage highlight" role="status">
        <span>
          Bugün {usage.break_minutes} dakikadan uzun süredir sohbet ediyorsun. Kısa bir mola iyi
          gelebilir.
        </span>
        <button type="button" className="ghost" onClick={() => setDismissedFor(usage.renews_at)}>
          Tamam
        </button>
      </div>
    )
  }

  return <p className="usage">Bugün kalan sohbet süren: {usage.remaining_minutes} dakika</p>
}
