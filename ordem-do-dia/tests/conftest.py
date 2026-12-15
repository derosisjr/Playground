import os
import sys

# os módulos vivem em ordem-do-dia/ e se importam sem pacote (`from coleta import ...`)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
