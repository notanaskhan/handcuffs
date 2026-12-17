"""F049: the Live binding tests pass to `TicketIssuer.issue` (an arm id and a mint time of 0 ns)."""

from hc.safety.tickets import LiveBinding

ARM_ID = "msg_testarm00001"
BIND = LiveBinding(ARM_ID, 0)
