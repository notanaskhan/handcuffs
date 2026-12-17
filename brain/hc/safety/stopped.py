"""The stop refusal (F034, spec S-7): once a session is stopped, nothing more is decided into input.

`deny.stopped` is the one rule id every stop check point uses (Session.submit / submit_confirmed before the
dispatcher, the Dispatcher after `decide` and before a ticket). It is a refusal, never a confirm: nothing
can approve past a stop. Only a new session clears it.
"""

from typing import Final

STOPPED: Final = "deny.stopped"
