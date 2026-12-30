import { useState } from 'react'
import { getTrace, type FormulationCycle, type FormulationTrace, type Trace } from '../api/chat'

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

const MECHANISMS: Record<string, string> = {
  sosyal_karsilastirma: 'sosyal karşılaştırma',
  kiskanclik: 'kıskançlık',
  haset: 'haset',
  oz_deger_tehdidi: 'öz değer tehdidi',
  rekabet: 'rekabet',
  oz_suclama: 'öz suçlama',
  birikmis_kizginlik: 'birikmiş kızgınlık',
}

const IMPACTS: Record<string, string> = {
  yok: 'yok',
  olumsuz_davranis: 'kasıtlı olumsuz davranış (fiziksel zarar değil)',
  ciddi_zarar_tehdidi: 'ciddi zarar tehdidi',
}

const HYPOTHESIS_STATUS: Record<string, string> = {
  dogrulanmamis: 'doğrulanmamış',
  dogrulandi: 'kullanıcı doğruladı',
}

const BASIS: Record<string, string> = {
  dogrulandi: 'kullanıcı doğruladı',
  ifade_edilen_duygu: 'söylenen duygu destekliyor',
  // Eski kayıtlar için (E2'den sonra kanıt sayılmıyor).
  tekrar_onerildi: 'art arda önerildi (eski kayıt)',
}

const ANSWERS: Record<string, string> = {
  acik_kabul: 'açık kabul',
  belirsiz_kabul: 'belirsiz (doğrulama sayılmadı)',
  ret: 'ret',
  yanit_yok: 'cevap yok',
}

const STRATEGIES: Record<string, string> = {
  guvenlik_akisi: 'güvenlik akışı',
  zarar_onleme: 'zararı önleme',
  oz_sefkat_bdt: 'BDT + öz şefkat',
  oz_farkindalik_bdt: 'BDT + öz farkındalık',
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

// BDT esinli adım (PR A): izde yazılıyordu, panelde gösterilmiyordu.
const BDT_PHASES: Record<string, string> = {
  anlama: 'anlama',
  onay: 'birlikte incelemek için izin',
  dusunce: 'düşünceyi bulma',
  inceleme: 'düşünceyi inceleme',
  adim: 'küçük adım',
}

function describeBdt(bdt: NonNullable<Trace['bdt']>): string {
  const phase =
    bdt.before === bdt.after
      ? BDT_PHASES[bdt.after] ?? bdt.after
      : `${BDT_PHASES[bdt.before] ?? bdt.before} → ${BDT_PHASES[bdt.after] ?? bdt.after}`
  return `${phase} (${bdt.reason})${bdt.used ? '; bu yanıt bu adımla yazıldı' : '; bu yanıtta kullanılmadı'}`
}

// Vaka formülasyonu (F1, gözlem modu). Tanı değildir; yanıtı henüz değiştirmez.
const ITEM_STATUS: Record<string, string> = {
  onerildi: 'önerildi',
  onaylandi: 'onaylandı',
  reddedildi: 'reddedildi',
  kapandi: 'kapandı',
  taslak: 'taslak',
}

const CYCLE_PARTS: Record<string, string> = {
  durum: 'durum',
  dusunce: 'düşünce',
  duygular: 'duygu',
  davranis: 'davranış',
}

const BEHAVIORS: Record<string, string> = {
  geri_cekilme: 'geri çekilme',
  kacinma: 'kaçınma',
  erteleme: 'erteleme',
  guvence_arama: 'güvence arama',
  diger: 'diğer',
}

const ITEM_KINDS: Record<string, string> = {
  sorun: 'sorun',
  dongu: 'döngü',
  hedef: 'hedef',
  deneme: 'deneme',
}

const ACTIONS: Record<string, string> = {
  eklendi: 'eklendi',
  guncellendi: 'güncellendi',
  etkin: 'etkin oldu',
  atlandi: 'atlandı',
  reddedildi: 'yazılmadı',
}

function describeCyclePart(cycle: FormulationCycle, part: string): string {
  if (!cycle.said.includes(part)) return `${CYCLE_PARTS[part]}: eksik`
  const status = cycle.status === 'onaylandi' ? 'onaylandı' : 'kullanıcı söyledi'
  let value = ''
  if (part === 'duygular') value = cycle.duygular.map((e) => EMOTIONS[e] ?? e).join(', ')
  else if (cycle.fields) value = `“${cycle.fields[part as 'durum' | 'dusunce' | 'davranis'] ?? ''}”`
  if (part === 'davranis' && cycle.davranis_turu)
    value += ` (${BEHAVIORS[cycle.davranis_turu] ?? cycle.davranis_turu})`
  return `${CYCLE_PARTS[part]}: ${value ? `${value}, ` : ''}${status}`
}

function describeFields(change: NonNullable<FormulationTrace['changes']>[number]): string {
  const fields = change.fields ?? (change.field ? [change.field] : [])
  if (!fields.length) return ''
  return `: ${fields.map((f) => (f === 'hedef_ifadesi' ? 'hedef' : CYCLE_PARTS[f] ?? f)).join(', ')}`
}

function FormulationSection({ formulation }: { formulation: FormulationTrace }) {
  if (formulation.error) {
    return <dd>bu turda güncellenemedi ({formulation.error}); yanıt etkilenmedi</dd>
  }
  const problems = formulation.state?.problems ?? []
  const plan = formulation.state?.plan
  const changes = formulation.changes ?? []
  return (
    <dd>
      <p>Tanı değildir; kullanıcının anlattıklarından çıkarılan çalışma notudur.</p>
      {problems.length ? (
        <ul>
          {problems.map((p, i) => (
            <li key={i}>
              {p.active ? 'Etkin sorun' : 'Sorun'}
              {p.text ? `: “${p.text}”` : ''} ({TOPICS[p.konu ?? ''] ?? p.konu},{' '}
              {ITEM_STATUS[p.status] ?? p.status}
              {p.pratik_sorun ? ', somut pratik sorun' : ''})
              {p.cycles.length > 0 && (
                <ul>
                  {p.cycles.map((c, j) => (
                    <li key={j}>
                      Döngü {j + 1} ({ITEM_STATUS[c.status] ?? c.status}):{' '}
                      {['durum', 'dusunce', 'duygular', 'davranis']
                        .map((part) => describeCyclePart(c, part))
                        .join('; ')}
                    </li>
                  ))}
                </ul>
              )}
              {p.goals.length > 0 && (
                <ul>
                  {p.goals.map((g, j) => (
                    <li key={j}>
                      Hedef{g.text ? `: “${g.text}”` : ''} ({ITEM_STATUS[g.status] ?? g.status})
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      ) : (
        <p>henüz sorun yok (somut bir durum anlatılınca eklenir)</p>
      )}
      <p>
        Teknik ve adım: {plan?.technique ? `${plan.technique} / ${plan.step ?? '-'}` : 'seçilmedi (gözlem modu)'}
      </p>
      <p>
        Bu turda:{' '}
        {formulation.reason
          ? `değişiklik yok (${formulation.reason})`
          : changes.length
            ? changes
                .map(
                  (c) =>
                    `${ITEM_KINDS[c.kind] ?? c.kind} ${ACTIONS[c.action] ?? c.action} (${c.reason}${describeFields(c)})`,
                )
                .join('; ')
            : 'değişiklik yok'}
      </p>
    </dd>
  )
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
                    {trace.llm.no_question_turn ? ', bu yanıtta soru sorulmadı (yansıtma)' : ''}
                    {trace.llm.interpersonal_instruction ? ', başkasına yönelik davranış talimatı eklendi' : ''}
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
                {trace.analysis.davranis_beyani ? '; davranış beyanı (doğrulama değildir)' : ''}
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
                {trace.analysis.kararsizlik ? ', iki yönlü duygu (kararsızlık) var' : ''}
                {trace.analysis.celiskili_duygu ? ', aynı anda iki farklı duygu var' : ''}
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
              {trace.listening_mode?.active && (
                <>
                  <dt>Dinleme modu</dt>
                  <dd>açık (kullanıcı analize izin verene kadar sürer)</dd>
                </>
              )}
              <dt>Seçilen strateji</dt>
              <dd>
                {STRATEGIES[trace.strategy.strategy] ?? trace.strategy.strategy} (kural{' '}
                {trace.strategy.rule_id})
              </dd>
              <dt>Strateji gerekçesi</dt>
              <dd>{trace.strategy.rationale}</dd>
              {trace.strategy.evidence && trace.strategy.evidence.length > 0 && (
                <>
                  <dt>Kanıtlar</dt>
                  <dd>{trace.strategy.evidence.join('; ')}</dd>
                </>
              )}
              {trace.strategy.fit && (
                <>
                  <dt>Uygunluk kontrolü</dt>
                  <dd>{trace.strategy.fit}</dd>
                </>
              )}
            </>
          )}
          {trace.hypotheses && (
            <>
              <dt>Olası mekanizmalar (hipotez)</dt>
              <dd>
                {trace.hypotheses.active.length
                  ? trace.hypotheses.active
                      .map(
                        (h) =>
                          `${MECHANISMS[h.mechanism] ?? h.mechanism}: ${HYPOTHESIS_STATUS[h.status] ?? h.status}${h.origin === 'onceki_tur' ? ', önceki turdan' : ''}${h.basis ? `, kanıt: ${BASIS[h.basis] ?? h.basis}` : ', yalnızca gözlem'}`,
                      )
                      .join('; ')
                  : 'yok'}
                {trace.hypotheses.rejected?.length
                  ? `; kullanıcı reddetti: ${trace.hypotheses.rejected.map((m) => MECHANISMS[m] ?? m).join(', ')}`
                  : ''}
                {trace.hypotheses.answered
                  ? `; sorulan hipoteze (${MECHANISMS[trace.hypotheses.answered] ?? trace.hypotheses.answered}) cevap: ${ANSWERS[trace.analysis?.sorulan_hipotez_cevabi ?? 'yanit_yok'] ?? ''}`
                  : ''}
                {trace.hypotheses.ignored?.length
                  ? `; yok sayıldı: ${trace.hypotheses.ignored.join(', ')}`
                  : ''}
                {trace.llm?.verification_target
                  ? `; doğrulatılacak: ${MECHANISMS[trace.llm.verification_target] ?? trace.llm.verification_target}${trace.llm.verification_asked ? ' (soruldu)' : ' (yanıtta soru yok)'}`
                  : ''}
              </dd>
            </>
          )}
          {trace.bdt && (
            <>
              <dt>BDT esinli adım</dt>
              <dd>{describeBdt(trace.bdt)}</dd>
            </>
          )}
          {trace.formulation && (
            <>
              <dt>Çalışma planı (BDT esinli formülasyon)</dt>
              <FormulationSection formulation={trace.formulation} />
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
