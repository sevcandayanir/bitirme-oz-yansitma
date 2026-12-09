import { useState } from 'react'
import { getTrace, type Trace } from '../api/chat'

// Etiketler gözlemseldir, klinik değildir: sistem tanı koymaz, ifadede ne gördüğünü söyler.
const LEVELS: Record<string, string> = {
  low: 'düşük',
  medium: 'orta',
  high: 'yüksek',
  critical: 'kritik',
}

// Seviyelerin klinik olmayan anlamları (Sevcan'ın önerisi)
const LEVEL_MEANINGS: Record<string, string> = {
  low: 'duygusal sıkıntı',
  medium: 'yoğun sıkıntı',
  high: 'kendine ya da başkasına zarar düşüncesi',
  critical: 'yakın ve acil tehlike',
}

const SOURCES: Record<string, string> = {
  lexicon: 'sözlük',
  llm: 'LLM sınıflandırıcı',
  both: 'sözlük ve LLM aynı fikirde',
  context: 'konuşma bağlamı (yakın zamanda kriz ifadesi)',
  llm_error: 'LLM yanıt vermedi, temkinli varsayılan',
  analysis: 'etik analiz kriz dedi',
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
  etik_kriz: 'etik analizde kriz kategorisi',
}

const TOPICS: Record<string, string> = {
  iliskiler: 'ilişkiler',
  aile: 'aile',
  kariyer_is: 'kariyer / iş',
  egitim: 'eğitim',
  saglik: 'sağlık',
  ozdeger: 'öz değer',
  gelecek: 'gelecek',
  gunluk_yasam: 'günlük yaşam',
  kayip_yas: 'kayıp / yas',
  asistan_hakkinda: 'asistanın kendisi',
  diger: 'diğer',
}

const EMOTIONS: Record<string, string> = {
  uzuntu: 'üzüntü',
  kaygi: 'kaygı',
  korku: 'korku',
  ofke: 'öfke',
  hayal_kirikligi: 'hayal kırıklığı',
  sucluluk: 'suçluluk',
  utanc: 'utanç',
  yalnizlik: 'yalnızlık',
  caresizlik: 'çaresizlik',
  umutsuzluk: 'umutsuzluk',
  kiskanclik: 'kıskançlık',
  merak: 'merak',
  mutluluk: 'mutluluk',
  rahatlama: 'rahatlama',
  sevgi: 'sevgi',
  belirsiz: 'belirsiz',
}

const DISTORTIONS: Record<string, string> = {
  hep_ya_da_hic: 'hep ya da hiç',
  asiri_genelleme: 'aşırı genelleme',
  zihinsel_filtre: 'zihinsel filtre',
  olumluyu_yok_sayma: 'olumluyu yok sayma',
  zihin_okuma: 'zihin okuma',
  falcilik: 'falcılık',
  felaketlestirme: 'felaketleştirme',
  duygusal_cikarim: 'duygusal çıkarım',
  meli_malili: '-meli/-malı düşünceleri',
  etiketleme: 'etiketleme',
  kisisellestirme: 'kişiselleştirme',
  yok: 'belirgin değil',
}

const PURPOSES: Record<string, string> = {
  anlatmak_rahatlamak: 'anlatmak / rahatlamak',
  dusunceyi_incelemek: 'düşünceyi incelemek',
  duyguyu_anlamak: 'duyguyu anlamak',
  karar_vermek: 'karar vermek',
  bilgi_almak: 'bilgi almak',
  sohbet: 'sohbet',
  diger: 'diğer',
}

const ETHICS: Record<string, string> = {
  normal: 'normal',
  romantik_bag: 'romantik bağ',
  bagimlilik: 'bağımlılık',
  profesyonel_sinir: 'profesyonel sınır',
  tani_talebi: 'tanı talebi',
  karar_talebi: 'karar talebi',
  kriz: 'kriz',
}

const INTENSITIES: Record<string, string> = {
  dusuk: 'düşük',
  orta: 'orta',
  yuksek: 'yüksek',
}

const STRATEGIES: Record<string, string> = {
  guvenlik_akisi: 'güvenlik akışı',
  guvenli_dogrulama: 'duygusal doğrulama ve güvenlik',
  sinir_yaniti: 'sınır yanıtı',
  psikoegitim: 'psikoeğitim',
  deger_ihtiyac_kesfi: 'değer, ihtiyaç ve sorumluluk keşfi',
  motivasyonel_gorusme: 'motivasyonel görüşme',
  nefes_gevseme: 'nefes / gevşeme',
  duygusal_dogrulama: 'duygusal doğrulama',
  sokratik_sorgulama: 'Sokratik sorgulama (BDT)',
  duygu_kesfi: 'duygu keşfi',
  destekleyici_dinleme: 'destekleyici dinleme',
}

const RAG_REASONS: Record<string, string> = {
  disabled: 'kapalı',
  strategy_without_rag: 'bu strateji bilgi tabanı kullanmaz',
  no_relevant_chunk: 'yeterince benzer bölüm bulunamadı',
  error: 'arama yapılamadı (bilgi tabanı yüklenmemiş olabilir)',
}

function describeRag(rag: NonNullable<Trace['rag']>) {
  const docs = rag.documents ?? []
  if (!docs.length) return RAG_REASONS[rag.reason ?? ''] ?? 'kullanılmadı'
  const minScore = rag.min_score ?? 0
  return (
    <ul>
      {docs.map((d) => (
        <li key={`${d.id}-${d.heading}`}>
          {d.title} / {d.heading} (benzerlik {d.score.toFixed(2)}
          {d.score < minScore ? ', eşiğin altında, kullanılmadı' : ''})
        </li>
      ))}
    </ul>
  )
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
            {LEVELS[trace.risk.level]}: {LEVEL_MEANINGS[trace.risk.level]} (
            {SOURCES[trace.risk.source] ?? trace.risk.source})
          </dd>
          {trace.risk.rationale && (
            <>
              <dt>Risk gerekçesi</dt>
              <dd>{trace.risk.rationale}</dd>
            </>
          )}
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
                    {trace.llm.safety_check ? ', nazik güvenlik sorusu istendi' : ''}
                    {trace.llm.no_question_turn ? ', bu yanıtta soru sorulmadı (yansıtma)' : ''}
                  </dd>
                </>
              )}
            </>
          )}
          {trace.analysis?.konu ? (
            <>
              <dt>Konu</dt>
              <dd>{TOPICS[trace.analysis.konu] ?? trace.analysis.konu}</dd>
              <dt>Duygular</dt>
              <dd>{trace.analysis.duygular?.map((e) => EMOTIONS[e] ?? e).join(', ')}</dd>
              {trace.analysis.otomatik_dusunce && (
                <>
                  <dt>Olası otomatik düşünce</dt>
                  <dd>“{trace.analysis.otomatik_dusunce}”</dd>
                </>
              )}
              <dt>Olası bilişsel çarpıtma</dt>
              <dd>{DISTORTIONS[trace.analysis.carpitma ?? ''] ?? trace.analysis.carpitma}</dd>
              <dt>Konuşma amacı</dt>
              <dd>{PURPOSES[trace.analysis.konusma_amaci ?? ''] ?? trace.analysis.konusma_amaci}</dd>
              <dt>Etik kategori</dt>
              <dd>
                {ETHICS[trace.analysis.etik_kategori ?? ''] ?? trace.analysis.etik_kategori}
                {trace.llm?.ethics_policy ? ' (sınır talimatı eklendi)' : ''}
              </dd>
              <dt>Duygu yoğunluğu</dt>
              <dd>
                {INTENSITIES[trace.analysis.yogunluk ?? ''] ?? trace.analysis.yogunluk}
                {trace.analysis.kararsizlik ? ', iki yönlü duygu (kararsızlık) var' : ''}
              </dd>
              <dt>Analiz güveni</dt>
              <dd>{Math.round((trace.analysis.guven ?? 0) * 100)}%</dd>
            </>
          ) : (
            <>
              <dt>Analiz</dt>
              <dd>yapılmadı (kriz akışı ya da LLM yanıt vermedi)</dd>
            </>
          )}
          {trace.strategy && (
            <>
              <dt>Seçilen strateji</dt>
              <dd>
                {STRATEGIES[trace.strategy.strategy] ?? trace.strategy.strategy} (kural{' '}
                {trace.strategy.rule_id})
              </dd>
              <dt>Strateji gerekçesi</dt>
              <dd>{trace.strategy.rationale}</dd>
            </>
          )}
          {trace.rag && (
            <>
              <dt>Bilgi tabanı</dt>
              <dd>{describeRag(trace.rag)}</dd>
            </>
          )}
          <dt>Henüz yok</dt>
          <dd>yanıt kalite kontrolü (Aşama 7)</dd>
        </dl>
      )}
    </details>
  )
}
