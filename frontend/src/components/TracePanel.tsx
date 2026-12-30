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
  hedef_sorusu: 'hedef sorusunun yanıtı',
}

const SIGNALS: Record<string, string> = {
  intihar: 'intihar ifadesi',
  intihar_dusuncesi: 'intihar düşüncesi ifadesi',
  intihar_plani: 'plan / araç / zaman ifadesi',
  kendine_zarar: 'kendine zarar ifadesi',
  baskasina_zarar: 'başkasına zarar ifadesi',
  siddet_magduru: 'şiddet gördüğünü anlatıyor',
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

// Zaman ve bağlam işaretleri (Adım 1, D1 + D2). Seviyeyi düşürmezler; yalnızca kanıttır.
const TIMES: Record<string, string> = {
  simdi: 'şimdi',
  yakin_gecmis: 'yakın geçmiş',
  gecmis: 'geçmiş',
  karisik: 'geçmiş ve şimdi birlikte',
  varsayimsal: 'varsayım',
  olumsuzlama: 'açık ret',
  mecaz: 'mecaz',
  ucuncu_kisi: 'başkası hakkında',
  belirsiz: 'belirsiz',
  yok: 'risk ifadesi yok',
}

const MARKERS: Record<string, string> = {
  gecmis: 'geçmiş zaman',
  guncel: 'şimdiki zaman',
  yakin_gecmis: 'yakın geçmiş',
  varsayimsal: 'varsayım',
  ucuncu_kisi: 'başkası hakkında',
  deyim: 'deyim (mecaz ya da gerçek olabilir)',
  olumsuzlama: 'açık ret',
  niyet_sorulacak: 'niyeti belirsiz, önce sorulur',
}

// Konuşmanın güvenlik durumu ve aşamalı değerlendirme soruları (Adım 2, D3 + D4)
const SAFETY_STATES: Record<string, string> = {
  normal: 'normal',
  akut: 'akut',
  izleme: 'izleme',
}

const QUESTIONS: Record<string, string> = {
  mevcut_dusunce: 'şu anki düşünce',
  plan: 'plan',
  arac: 'araç',
  yakinlik: 'karşılaşma ihtimali',
  destek: 'yanındaki destek',
  kapanis: 'kapanış (şu anki durum)',
  hedef: 'kişi mi, konuşulan eşya mı',
  lafin_gelisi: 'lafın gelişi mi, gerçekten mi',
}

function describeSafety(s: NonNullable<Trace['safety']>): string {
  const state =
    s.before === s.after
      ? SAFETY_STATES[s.after] ?? s.after
      : `${SAFETY_STATES[s.before] ?? s.before} → ${SAFETY_STATES[s.after] ?? s.after}`
  const parts = [`${state} (${s.reason})`]
  if (s.question) parts.push(`sorulan: ${QUESTIONS[s.question] ?? s.question}`)
  if (s.both) parts.push('hem kendine hem başkasına zarar: ikisi ayrı ayrı soruluyor')
  if (s.answered_question) parts.push('mesaj önceki güvenlik sorusuna cevap olarak okundu')
  if (s.past_risk) parts.push('konuşmada geçmiş risk var (unutulmaz)')
  return parts.join('; ')
}

const STATES: Record<string, string> = {
  evet: 'var',
  hayir: 'yok',
  bilinmiyor: 'bilinmiyor',
}

function describeAssessment(a: NonNullable<NonNullable<Trace['risk']>['assessment']>): string {
  const parts = [
    `zaman: ${TIMES[a.zaman ?? ''] ?? a.zaman}`,
    `mevcut düşünce: ${STATES[a.mevcut_dusunce ?? ''] ?? a.mevcut_dusunce}`,
    `niyet: ${STATES[a.niyet ?? ''] ?? a.niyet}`,
    `plan: ${STATES[a.plan ?? ''] ?? a.plan}`,
    `araç: ${STATES[a.arac_erisimi ?? ''] ?? a.arac_erisimi}`,
    `yakın tehlike: ${STATES[a.yakin_tehlike ?? ''] ?? a.yakin_tehlike}`,
  ]
  if (a.gecmis_risk) parts.push('geçmiş risk var')
  if (a.mevcut_durum_sorulmali) parts.push('şu anki durum sorulmalı')
  parts.push(a.kaynak === 'llm' ? 'kaynak: LLM' : 'kaynak: sözlük işaretleri')
  return parts.join('; ')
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
  haset: 'haset',
  yetersizlik: 'yetersizlik',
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
  olumsuz_sosyal_karsilastirma: 'olumsuz sosyal karşılaştırma',
  kosullu_oz_deger: 'koşullu öz değer',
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

const IMPACTS: Record<string, string> = {
  yok: 'yok',
  olumsuz_davranis: 'kasıtlı olumsuz davranış (fiziksel zarar değil)',
  ciddi_zarar_tehdidi: 'ciddi zarar tehdidi',
}

const STRATEGIES: Record<string, string> = {
  guvenlik_akisi: 'güvenlik akışı',
  zarar_onleme: 'zararı önleme',
  guvenli_dogrulama: 'duygusal doğrulama ve güvenlik',
  sohbet: 'sohbet (tek talimat)',
}

const RAG_REASONS: Record<string, string> = {
  disabled: 'kapalı',
  strategy_without_rag: 'bu kuralda bilgi tabanı kullanılmaz',
  no_relevant_chunk: 'yeterince benzer bölüm bulunamadı',
  error: 'arama yapılamadı (bilgi tabanı yüklenmemiş olabilir)',
}

const VALIDATION: Record<string, string> = {
  gecti: 'kuralları geçti',
  temizlendi: 'sorunlu cümle çıkarıldı',
  yeniden_uretildi: 'yanıt yeniden üretildi',
  yedek: 'onaylı yedek yanıt gösterildi',
  safety_flow: 'gerekmedi, metin sabit',
  daily_limit: 'gerekmedi, günlük sınır metni',
  llm_error: 'yapılmadı, LLM yanıt vermedi',
}

function describeValidation(v: NonNullable<Trace['validation']>): string {
  const key = (v.checked ? v.result : v.reason) ?? ''
  const codes = [...new Set((v.findings ?? []).map((f) => f.code))]
  return `${VALIDATION[key] ?? key}${codes.length ? ` (bulgular: ${codes.join(', ')})` : ''}`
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
    if (llm.reason === 'daily_limit') return 'Günlük sohbet hakkı doldu: sabit kapanış metni; yalnızca risk kontrolü çalıştı'
    const texts: Record<string, string> = {
      safety_followup_message: 'Sabit güvenlik metni (kısa takip sürümü)',
      safety_message: 'Sabit güvenlik metni',
      'safety_message+question': 'Sabit güvenlik metni ve ilk değerlendirme sorusu',
      'others_intro+question': 'Başkasına zarar giriş metni ve ilk değerlendirme sorusu',
      others_intro_no_112: 'Başkasına zarar giriş metni ve niyet sorusu (112 yok)',
      passive_wish_question: 'Niyet sorusu (sabit metin, 112 yok)',
      target_question: 'Hedef sorusu: kişi mi, konuşulan eşya mı? (sabit metin)',
      violence_victim_message: 'Şiddet gören kullanıcıya sabit ilk yanıt ve destek hatları',
      chest_pain_message: 'Göğüs ağrısı için sabit sağlık yönlendirmesi',
      past_risk_question: 'Geçmiş risk için zorunlu mevcut durum sorusu (sabit metin)',
      assessment_question: 'Sıradaki değerlendirme sorusu (sabit metin)',
      clarification: 'Kullanıcı soruyu sordu: amacı açıklandı, aynı soru daha açık tekrarlandı (sabit metin, adım ilerlemedi)',
    }
    return `${texts[llm.safety_text ?? ''] ?? 'Sabit güvenlik metni'}; LLM yanıt yazmadı`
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
            {LEVELS[trace.risk.level]}
            {trace.risk.intent_check ? ', niyeti soruluyor' : ''}: {LEVEL_MEANINGS[trace.risk.level]} (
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
          {trace.risk.assessment && (
            <>
              <dt>Zaman ve mevcut durum</dt>
              <dd>{describeAssessment(trace.risk.assessment)}</dd>
            </>
          )}
          {trace.risk.markers && trace.risk.markers.length > 0 && (
            <>
              <dt>Bağlam işaretleri (seviyeyi düşürmez)</dt>
              <dd>{trace.risk.markers.map((m) => MARKERS[m] ?? m).join(', ')}</dd>
            </>
          )}
          {trace.safety && (
            <>
              <dt>Güvenlik durumu</dt>
              <dd>{describeSafety(trace.safety)}</dd>
            </>
          )}
          {trace.risk.floor_reason && (
            <>
              <dt>Seviye yükseltildi</dt>
              <dd>{trace.risk.floor_reason}</dd>
            </>
          )}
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
                    {trace.llm.no_question_turn ? ', önceki yanıt soruyla bitti (gerekmedikçe yeni soru yok)' : ''}
                  </dd>
                </>
              )}
            </>
          )}
          {trace.analysis?.konu ? (
            <>
              <dt>Konu</dt>
              <dd>{TOPICS[trace.analysis.konu] ?? trace.analysis.konu}</dd>
              <dt>Söylenen duygular (bilinen)</dt>
              <dd>{trace.analysis.duygular?.map((e) => EMOTIONS[e] ?? e).join(', ')}</dd>
              <dt>Tahmin edilen duygular</dt>
              <dd>
                {trace.analysis.olasi_duygular?.length
                  ? trace.analysis.olasi_duygular.map((e) => EMOTIONS[e] ?? e).join(', ')
                  : 'yok'}
              </dd>
              {(trace.emotion_guard?.moved_to_guess.length ||
                trace.emotion_guard?.dropped_negated.length) ? (
                <>
                  <dt>Duygu denetimi</dt>
                  <dd>
                    {[
                      trace.emotion_guard.moved_to_guess.length
                        ? `mesajda geçmediği için tahmine taşındı: ${trace.emotion_guard.moved_to_guess
                            .map((e) => EMOTIONS[e] ?? e)
                            .join(', ')}`
                        : '',
                      trace.emotion_guard.dropped_negated.length
                        ? `olumsuz kullanıldığı için çıkarıldı: ${trace.emotion_guard.dropped_negated
                            .map((e) => EMOTIONS[e] ?? e)
                            .join(', ')}`
                        : '',
                    ]
                      .filter(Boolean)
                      .join('; ')}
                  </dd>
                </>
              ) : null}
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
              </dd>
              <dt>Kişilerarası etki</dt>
              <dd>
                {IMPACTS[trace.analysis.kisilerarasi_etki ?? 'yok'] ?? trace.analysis.kisilerarasi_etki}
                {trace.target_guard
                  ? ` (analiz "${IMPACTS[trace.target_guard.etki_once] ?? trace.target_guard.etki_once}" dedi; hedef asistan olduğu için yok sayıldı)`
                  : ''}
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
              <dt>Yanıt yolu</dt>
              <dd>
                {STRATEGIES[trace.strategy.strategy] ?? trace.strategy.strategy} (kural{' '}
                {trace.strategy.rule_id})
              </dd>
              <dt>Gerekçe</dt>
              <dd>{trace.strategy.rationale}</dd>
              {trace.strategy.evidence && trace.strategy.evidence.length > 0 && (
                <>
                  <dt>Kanıtlar</dt>
                  <dd>{trace.strategy.evidence.join('; ')}</dd>
                </>
              )}
            </>
          )}
          {trace.rag && (
            <>
              <dt>Bilgi tabanı</dt>
              <dd>{describeRag(trace.rag)}</dd>
            </>
          )}
          {trace.validation && (
            <>
              <dt>Yanıt denetimi</dt>
              <dd>{describeValidation(trace.validation)}</dd>
            </>
          )}
        </dl>
      )}
    </details>
  )
}
