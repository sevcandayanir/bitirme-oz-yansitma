"""Yanıt denetimi (Aşama 7).

LLM'in yazdığı yanıt kullanıcıya gitmeden önce burada denetlenir:

    context.py         denetime giren tur bilgisi (strateji, soru izni, 112 izni)
    rules.py           kural katmanı (R1-R10)
    judge.py           LLM hakemi (H1-H9)
    service.py         üret, denetle, bir kez yeniden üret, yine kalırsa yedek yanıt
    fallbacks_tr.yaml  strateji grubuna göre yedek yanıtlar

Hakem ayarla açılır (VALIDATOR_LLM_ENABLED) ve ölçülene kadar kapalıdır. Plan ve
kararlar `docs/dogrulayici.md` içinde.
"""
