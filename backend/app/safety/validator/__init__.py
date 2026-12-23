"""Yanıt denetimi (Aşama 7).

LLM'in yazdığı yanıt kullanıcıya gitmeden önce burada denetlenir:

    context.py         denetime giren tur bilgisi (strateji, soru izni, 112 izni)
    rules.py           kural katmanı (R1-R10)
    service.py         üret, denetle, bir kez yeniden üret, yine kalırsa yedek yanıt
    fallbacks_tr.yaml  strateji grubuna göre yedek yanıtlar

LLM hakemi sonraki adımda (7c) eklenecek; plan ve kararlar `docs/dogrulayici.md` içinde.
"""
