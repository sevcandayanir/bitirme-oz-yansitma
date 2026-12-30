import { api } from './client'

export type PrivacyInfo = {
  provider: 'gemini' | 'openai' | 'fake'
  controller: string
  contact: string
}

const PROVIDERS = {
  openai: {
    name: 'OpenAI',
    note: 'OpenAI, gönderilen metinleri kötüye kullanım denetimi için 30 güne kadar saklayabilir.',
  },
  gemini: {
    name: 'Google',
    note:
      'Google, ücretsiz sürümde gönderilen metinleri ürünlerini geliştirmek için kullanabilir ve ' +
      'bu metinleri çalışanları okuyabilir. Bu yüzden kişisel ya da hassas bilgi yazma.',
  },
  fake: {
    name: 'OpenAI veya Google',
    note: 'Şu an deneme modundasın, mesajların dışarı gönderilmiyor.',
  },
}

// Aydınlatma metni. Danışman onaylı taslaktan (28 Aralık 2026, karar 5.2). Metin değişirse
// backend'deki consent_version artırılır.
export function privacyNotice(info: PrivacyInfo): { title: string; text: string }[] {
  const { name, note } = PROVIDERS[info.provider]
  return [
    {
      title: 'Veri sorumlusu',
      text:
        info.controller ||
        'BetweenUs bir bitirme projesidir ve yayımlanmayacaktır. Verilerden projeyi geliştiren ' +
          'öğrenci sorumludur.',
    },
    {
      title: 'Hangi veriler',
      text:
        'Takma adın, şifrelenmiş parolan, isteğe bağlı doldurduğun profil bilgileri ve ' +
        'yaptıysan kısa tanışma testi yanıtların, sohbet ' +
        'mesajların, açarsan önceki sohbetlerinden tutulan kısa not, sistemin risk ' +
        'değerlendirmesi, günlük kullanım süren ve verdiğin onayların kaydı. Gerçek adını, ' +
        'e-postanı ve telefonunu istemiyoruz. Yazdıkların ruh sağlığınla ilgili bilgi içerebilir.',
    },
    {
      title: 'Neden',
      text:
        'Sana yanıt üretmek, riskli bir durumda güvenlik bilgisi göstermek ve günlük kullanım ' +
        'süresini hesaplamak için.',
    },
    {
      title: 'Kime gidiyor',
      text:
        'Yanıtın üretilebilmesi için mesajların ve doldurduysan profil bilgilerin ve ' +
        'tanışma testi yanıtların yurt dışındaki ' +
        `${name} yapay zekâ hizmetine gönderilir. Sistemin kriz ifadesi olarak tanıdığı bazı ` +
        'mesajlar gönderilmez, ama bunun her mesajda çalışacağı garanti edilemez.',
    },
    {
      title: 'Ne kadar süre',
      text:
        'Verilerin sen silene kadar kalır. Tek bir sohbeti ya da hesabını istediğin zaman ' +
        `silebilirsin. ${note}`,
    },
    {
      title: 'Hukuki sebep',
      text:
        'Açık rızan. Bu bir deneme sürümüdür; uygulama yayımlanacak olursa yurt dışına aktarımın ' +
        'hukuki dayanağı ayrıca netleştirilir.',
    },
    {
      title: 'Hakların',
      text:
        'Verilerine erişme, düzeltilmesini ya da silinmesini isteme ve 6698 sayılı Kanunun 11. ' +
        'maddesindeki diğer haklarını kullanabilirsin. ' +
        (info.contact
          ? `Başvuru: ${info.contact}`
          : 'Bunun için uygulamayı sana denemen için veren öğrenciye söylemen yeterli.'),
    },
  ]
}

type Consent = { type: string; text: string }
export type ConsentGroup = { title: string; showsNotice?: boolean; note?: string; items: Consent[] }

// Aydınlatma ile açık rıza ayrı bölümlerde durur.
export function consentGroups(info: PrivacyInfo): ConsentGroup[] {
  return [
    {
      title: 'Aydınlatma metni',
      showsNotice: true,
      items: [{ type: 'aydinlatma', text: 'Aydınlatma metnini okudum ve anladım.' }],
    },
    {
      title: 'Açık rıza',
      note:
        'Rızanı istediğin zaman geri alabilirsin. Geri aldığında sohbet hizmeti çalışamaz ve ' +
        'hesabını silebilirsin.',
      items: [
        {
          type: 'veri_isleme',
          text:
            'Ruh sağlığımla ilgili bilgi içerebilecek mesajlarımın ve profil bilgilerimin, bana ' +
            'yanıt üretilmesi ve güvenlik değerlendirmesi yapılması amacıyla işlenmesine açık ' +
            'rıza veriyorum.',
        },
        {
          type: 'yurtdisi_aktarim',
          text:
            `Bu verilerin aynı amaçla yurt dışındaki ${PROVIDERS[info.provider].name} yapay zekâ ` +
            'hizmetine aktarılmasına, olası riskler hakkında bilgilendirilmiş olarak açık rıza ' +
            'veriyorum.',
        },
      ],
    },
    {
      title: 'Bilgilendirme ve yaş',
      items: [
        {
          type: 'bilgilendirme',
          text:
            'Bu sistemin bir psikolog veya terapist olmadığını, tanı ve tedavi sunmadığını ve ' +
            'acil durumlarda 112’yi aramam gerektiğini biliyorum.',
        },
        { type: 'yas_beyani', text: '18 yaşından büyüğüm.' },
      ],
    },
  ]
}

export const getPrivacyInfo = () => api<PrivacyInfo>('/auth/privacy')

type Token = { access_token: string }

export async function register(
  nickname: string,
  password: string,
  consents: string[],
): Promise<string> {
  const body = { nickname, password, accepted_consents: consents }
  const result = await api<Token>('/auth/register', { method: 'POST', body: JSON.stringify(body) })
  return result.access_token
}

export async function login(nickname: string, password: string): Promise<string> {
  const result = await api<Token>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ nickname, password }),
  })
  return result.access_token
}
