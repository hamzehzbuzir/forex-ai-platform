# دليل دمج AI Trading Engine V1.1 مع مشروع Forex AI

## المكان المقترح
ضع مجلد `ai_trading_engine` داخل مجلد الـ Backend بجانب مجلد `app`:

```text
forex-ai-platform/
└─ backend/
   ├─ app/
   ├─ ai_trading_engine/
   ├─ requirements.txt
   └─ start.ps1
```

## PowerShell
من داخل `backend`:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r .\ai_trading_engine\requirements.txt
```

اختبار الـ package:

```powershell
python -c "from ai_trading_engine.orchestrator.decision_engine import DecisionEngine; print('AI ENGINE OK')"
```

## PostgreSQL
مشروعك الأساسي يستخدم PostgreSQL، لذلك استخدم:

```python
from ai_trading_engine.database.sqlalchemy_trade_store import SQLAlchemyTradeStore

store = SQLAlchemyTradeStore(database_url=DATABASE_URL)
```

سيتم إنشاء جدولين منفصلين: `ai_trades` و `ai_model_versions`.

## إنشاء المحرك

```python
from ai_trading_engine.orchestrator.decision_engine import DecisionEngine
from ai_trading_engine.market_condition.regime_classifier import RegimeClassifier
from ai_trading_engine.risk.risk_manager import RiskManager, RiskConfig
from ai_trading_engine.strategies import build_default_strategies

engine = DecisionEngine(
    strategies=build_default_strategies(),
    regime_classifier=RegimeClassifier(),
    risk_manager=RiskManager(RiskConfig(account_balance=equity)),
    confidence_model=promoted_bundle.confidence_model,
    strategy_selector=promoted_bundle.strategy_selector,
    min_confidence_to_trade=0.70,
)
```

## MT5 SymbolSpec
لا تستخدم pip ثابت لكل الأزواج. خذ بيانات `symbol_info()` من MT5 وحولها إلى:

```python
from ai_trading_engine.risk.risk_manager import SymbolSpec

spec = SymbolSpec(
    tick_size=info.trade_tick_size,
    tick_value_per_lot=info.trade_tick_value,
    contract_size=info.trade_contract_size,
    volume_min=info.volume_min,
    volume_max=info.volume_max,
    volume_step=info.volume_step,
)
```

ثم مرر `symbol_spec=spec` إلى `engine.decide()`.

## مهم
- لا تربط النسخة مباشرة بحساب Real قبل Backtest + Walk Forward + Demo.
- `70% confidence` هي درجة ثقة للنموذج وليست ضمان ربح 70%.
- كل Demo trade للـ Candidate يجب حفظ `model_version` الخاص به، وهذا الإصدار يفرض عزل نتائج كل Candidate في Promotion Gate.
