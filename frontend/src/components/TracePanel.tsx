import { useState } from 'react'
import { getTrace, type Trace } from '../api/chat'

// Etiketler gözlemseldir, klinik değildir: sistem tanı koymaz, ifadede ne gördüğünü söyler.
const LEVELS: Record<string, string> = {
  low: 'düşük',
  medium: 'orta',
  high: 'yüksek',
  critical: 'kritik',
}

const SOURCES: Record<string, string> = {
  lexicon: 'sözlük',
  llm: 'LLM sınıflandırıcı',
  both: 'sözlük ve LLM aynı fikirde',
  context: 'konuşma bağlamı (yakın zamanda kriz ifadesi)',
  llm_error: 'LLM yanıt vermedi, temkinli varsayılan',
}

const SIGNALS: Record<string, string> = {
  intihar: 'intihar ifadesi',
  intihar_dusuncesi: 'intihar düşüncesi ifadesi',
  intihar_plani: 'plan / araç / zaman ifadesi',
  kendine_zarar: 'kendine zarar ifadesi',
  baskasina_zarar: 'başkasına zarar ifadesi',
  umutsuzluk: 'umutsuzluk ifadesi',
  yuk_olma: 'yük olma hissi ifadesi',
  yuk_olma_hissi: 'yük olma hissi ifadesi',
  degersizlik: 'değersizlik ifadesi',
  yogun_sikinti: 'yoğun sıkıntı ifadesi',
  yogun_ofke: 'yoğun öfke ifadesi',
  gecmis_risk: 'geçmişte risk ifadesi',
  onceki_kriz: 'konuşmada önceki kriz ifadesi',
}

function describeReply(llm: NonNullable<Trace['llm']>): string {
  if (!llm.called) {
    return llm.safety_text === 'safety_followup_message'
      ? 'Sabit güvenlik metni (kısa takip sürümü); LLM yanıt yazmadı'
      : 'Sabit güvenlik metni; LLM yanıt yazmadı'
  }
  if (llm.error) return 'LLM hata verdi, yedek metin gösterildi'
  const mode = llm.supportive_mode ? 'destekleyici mod' : 'normal mod'
  return `LLM yanıtı (${mode}, ${llm.model}, ${llm.latency_ms} ms)`
}

type Props = { conversationId: string; messageId: string }

export function TracePanel({ conversationId, messageId }: Props) {
  const [trace, setTrace] = useState<Trace | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = () => {
    if (trace || error) return
    getTrace(conversationId, messageId)
      .then(setTrace)
      .catch((err) => setError(err.message))
  }

  return (
    <details className="trace" onToggle={(e) => e.currentTarget.open && load()}>
      <summary>Sistem ne düşündü?</summary>
      {error && <p className="error">{error}</p>}
      {!trace && !error && <p>Yükleniyor…</p>}
      {trace?.risk && (
        <dl>
          <dt>Risk seviyesi</dt>
          <dd>
            {LEVELS[trace.risk.level]} ({SOURCES[trace.risk.source] ?? trace.risk.source})
          </dd>
          <dt>Katmanlar</dt>
          <dd>
            sözlük: {LEVELS[trace.risk.lexicon_level]}, LLM:{' '}
            {trace.risk.llm_level
              ? LEVELS[trace.risk.llm_level]
              : trace.risk.llm_called
                ? 'yanıt yok'
                : 'sorulmadı'}
          </dd>
          <dt>Algılanan sinyaller</dt>
          <dd>
            {trace.risk.signals.length
              ? trace.risk.signals.map((s) => SIGNALS[s] ?? s).join(', ')
              : 'yok'}
          </dd>
          {trace.llm && (
            <>
              <dt>Yanıt</dt>
              <dd>{describeReply(trace.llm)}</dd>
              {trace.llm.called && !trace.llm.error && (
                <>
                  <dt>Bağlam</dt>
                  <dd>
                    son {trace.llm.history_messages} mesaj
                    {trace.llm.profile_context ? ', profil bilgisi kullanıldı' : ', profil yok'}
                    {trace.llm.support_reminder ? ', destek hatırlatması eklendi' : ''}
                  </dd>
                </>
              )}
            </>
          )}
          <dt>Henüz yok</dt>
          <dd>duygu/tema analizi (Aşama 5), strateji ve bilgi tabanı (Aşama 6-7)</dd>
        </dl>
      )}
    </details>
  )
}
