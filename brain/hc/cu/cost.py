"""vision-core: one task's computer-use spend (human 2026-12-23: verify cents per task; target <= $0.05 for a
5-10 step task). Token counts come from the API's `usage`; prices per 1M tokens are the docs' list prices
(design note § 0, read 2026-12-23: Sonnet 5.6 $2 in / $10 out, cache reads $0.10; cache writes at the 5-minute
rate, 1.25x input). An unknown model is priced at Sonnet 5.6's rates and marked approximate. Integers only
(micro-dollars) so the steps log takes it."""

from dataclasses import dataclass

from hc.providers.computer_use import CuUsage

# model -> (input, output, cache read, cache write) USD per 1M tokens
PRICES = {  # ADR 0086 (pricing read 2026-12-25): cache reads 5% of input on these models, writes 1.25x
    "claude-sonnet-5-6": (2.0, 10.0, 0.10, 2.5),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
    "claude-opus-5-6": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
}
DEFAULT = PRICES["claude-sonnet-5-6"]


@dataclass
class Spend:
    model: str
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0
    model_ms: int = 0

    def add(self, usage: CuUsage, model_ms: float) -> None:
        self.turns += 1
        self.input_tokens += max(0, usage.input_tokens)
        self.output_tokens += max(0, usage.output_tokens)
        self.cache_read += max(0, usage.cache_read)
        self.cache_write += max(0, usage.cache_write)
        self.model_ms += max(0, int(model_ms))

    @property
    def approximate(self) -> bool:
        return self.model not in PRICES

    def micro_usd(self) -> int:
        price_in, price_out, price_read, price_write = PRICES.get(self.model, DEFAULT)
        dollars = (self.input_tokens * price_in + self.output_tokens * price_out
                   + self.cache_read * price_read
                   + self.cache_write * price_write) / 1_000_000  # fmt: skip
        return round(dollars * 1_000_000)

    def line(self) -> str:
        cents = self.micro_usd() / 10_000
        mark = "~" if self.approximate else ""
        return (f"cost {mark}{cents:.2f}¢ ({self.turns} model call(s): {self.input_tokens} in, "
                f"{self.cache_read} "
                f"cached, {self.cache_write} cache-write, {self.output_tokens} out)")  # fmt: skip
