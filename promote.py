"""python promote.py fixed     moves the production label to the Fixed prompt
python promote.py original  moves it back
"""
import sys

from app import promptstore
from app.tracing import Tracer

to = (sys.argv[1] if len(sys.argv) > 1 else "fixed").lower()
if to not in ("fixed", "original"):
    sys.exit("usage: python promote.py fixed|original")
tracer = Tracer()
if not tracer.enabled:
    sys.exit("Langfuse keys are not set, so there is nothing to promote.")
print("production is now:", promptstore.promote(tracer, to))
