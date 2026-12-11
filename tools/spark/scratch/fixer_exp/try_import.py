import os, sys
sys.path.insert(0, os.path.expanduser("~/src/fixer_exp"))
import fixer_env  # noqa
import importlib, traceback
for m in ["imaginaire.lazy_config", "cosmos_predict2.conditioner", "cosmos_predict2.tokenizers.tokenizer", "cosmos_predict2.models.utils", "cosmos_predict2.configs.base.config_text2image", "cosmos_predict2.pipelines.text2image", "model"]:
    try:
        importlib.import_module(m); print("OK", m)
    except Exception as e:
        print("FAIL", m, type(e).__name__, e); traceback.print_exc(limit=-4); break
