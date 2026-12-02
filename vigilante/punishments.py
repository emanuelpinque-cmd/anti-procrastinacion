"""Progressive punishment.

  1st time : popup (orange) + notification
  2nd time : popup (red) + close the culprit: Ctrl+W if it is the browser,
             close the window if it is another app
  3rd+     : popup (red, shaking) + sound + browser: Ctrl+W again /
             other app: kill the process (only if Sonnet confirmed it
             or it is a blacklisted app)
Apps in lists.never_kill (terminal, editors) only get the popup.
The counter goes down by 1 every `reset_minutes` of continuous focus.
"""

import logging
import time

from . import actions as actions_module
from .i18n import language, tr

log = logging.getLogger("punishments")

# (Spanish, English) popup titles, translated where they are shown
TITLES = {1: ("TE ESTOY VIENDO", "I SEE YOU"), 2: ("SEGUNDA VEZ", "SECOND TIME"), 3: ("BASTA", "ENOUGH")}


class Punishments:
    def __init__(self, cfg, actions, session):
        self.actions = actions
        self.session = session
        self.reset_seconds = cfg["punishments"]["reset_minutes"] * 60
        self.strikes = 0
        self.last_distraction = time.time()

    def update_reset(self):
        """Call on every tick: lower the counter after a long focused stretch."""
        if self.strikes > 0 and time.time() - self.last_distraction > self.reset_seconds:
            self.strikes = self.strikes - 1
            self.last_distraction = time.time()
            log.info(tr("Buen rato concentrado: reincidencias bajan a %d", "Good focused stretch: strikes go down to %d"), self.strikes)
            # kwargs are persisted JSON keys
            self.session.add_event("reset", strikes=self.strikes)

    def apply(self, culprit, message, source, strong_confirmed):
        """Apply the next step of the ladder.

        culprit: window dict to act on, or None (phone, absent: nothing to close).
        source: "level0" or the model name.
        strong_confirmed: True if a kill is allowed (Sonnet confirmed or blacklist).
        Returns the action description.
        """
        self.strikes = self.strikes + 1
        self.last_distraction = time.time()
        n = self.strikes
        if not message:
            message = tr("Volvé a la clase.", "Go back to the lesson.")
        a = self.actions

        action = "popup"
        if culprit is not None and a.is_protected(culprit):
            # Terminal, editor...: never closed or killed, only the popup
            culprit = None
            action = "popup (protected app)"

        if n == 1:
            a.popup(1, tr(*TITLES[1]), message)
        elif n == 2 or not strong_confirmed:
            if culprit is not None:
                if a.is_browser(culprit):
                    action = a.close_tab(culprit)
                else:
                    action = a.close_window(culprit)
            a.popup(2, tr(*TITLES[2]) if n == 2 else tr(*TITLES[3]), message)
        else:
            if culprit is not None:
                if a.is_browser(culprit):
                    # Never kill the browser: Meet is there
                    action = a.close_tab(culprit)
                else:
                    action = a.kill(culprit)
            a.popup(3, tr(*TITLES[3]), message)
            a.play_sound()
        a.notify(tr("Vigilante (%da vez)", "Vigilante (time #%d)") % n, message, urgent=n >= 2)

        title = ""
        window_class = ""
        if culprit is not None:
            title = culprit["title"]
            window_class = culprit["window_class"]
        shown_source = source
        if source == "level0" and language() == "es":
            shown_source = "nivel0"
        log.warning(tr("Castigo #%d (%s): %s %s", "Punishment #%d (%s): %s %s"), n, shown_source,
                    actions_module.action_text(action), title[:60])
        # kwargs are persisted JSON keys
        self.session.add_event("action", strike=n, origin=source, action=action,
                               window=window_class, title=title, message=message)
        return action
