"""Estado da execução de login (memória do processo, não persiste)."""

from __future__ import annotations

from dataclasses import dataclass

from senha_field_account import account_emails_equal, normalize_account_compare


@dataclass
class LoginSession:
    conta: str
    account_confirmed_in_run: bool = False

    def normalized_conta(self) -> str:
        return normalize_account_compare(self.conta)

    def mark_account_selected(self, ocr_line_text: str) -> bool:
        if not account_emails_equal(self.conta, ocr_line_text):
            return False
        self.account_confirmed_in_run = True
        return True

    def skip_email_on_password_screen(self) -> bool:
        return self.account_confirmed_in_run
