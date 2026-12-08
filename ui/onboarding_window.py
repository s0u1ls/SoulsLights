import re
import customtkinter as ctk


def _is_valid_ig(ig: str) -> bool:
    return bool(re.match(r"^(?!.*\.\.)(?!\.)[a-zA-Z0-9._]{1,30}(?<!\.)$", ig))


class OnboardingWindow(ctk.CTk):
    """First-launch onboarding dialog collecting user's name and Instagram ID."""

    def __init__(self, config_mgr):
        super().__init__()
        self.config_mgr = config_mgr
        self.completed = False
        self._attempted = False

        ctk.set_appearance_mode("dark")
        self.title("Welcome to SoulsLights")
        self.geometry("420x340")
        self.resizable(False, False)
        self.configure(fg_color="#0b0b12")

        frame = ctk.CTkFrame(self, fg_color="#141422", corner_radius=14, border_width=1, border_color="#2a2a42")
        frame.pack(fill="both", expand=True, padx=18, pady=18)

        ctk.CTkLabel(
            frame, text="Welcome to SoulsLights", font=("Segoe UI", 20, "bold"), text_color="#f4f4ff"
        ).pack(pady=(20, 4))
        ctk.CTkLabel(
            frame, text="Please enter your proper first name and Instagram ID.", font=("Segoe UI", 12), text_color="#9a9ab8"
        ).pack(pady=(0, 16))

        self.name_entry = ctk.CTkEntry(
            frame, placeholder_text="First Name", height=38, fg_color="#0e0e18", border_color="#2e2e4a"
        )
        self.name_entry.pack(fill="x", padx=24, pady=(0, 10))

        self.ig_entry = ctk.CTkEntry(
            frame, placeholder_text="Instagram ID (e.g. @username)", height=38, fg_color="#0e0e18", border_color="#2e2e4a"
        )
        self.ig_entry.pack(fill="x", padx=24, pady=(0, 8))

        self.err_label = ctk.CTkLabel(frame, text="", font=("Segoe UI", 11), text_color="#f87171")
        self.err_label.pack(pady=(0, 8))

        ctk.CTkButton(
            frame,
            text="Continue",
            height=40,
            fg_color="#7c3aed",
            hover_color="#6d28d9",
            font=("Segoe UI", 13, "bold"),
            command=self._submit,
        ).pack(fill="x", padx=24, pady=(0, 16))

        self.bind("<Return>", lambda _e: self._submit())
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _submit(self):
        name = self.name_entry.get().strip()
        ig = self.ig_entry.get().strip().lstrip("@")
        if not name:
            self.err_label.configure(text="Please enter your proper first name.")
            return
        if not ig or not _is_valid_ig(ig):
            self.err_label.configure(text="Please enter a valid Instagram username.")
            return
        if not self._attempted:
            self._attempted = True
            self.err_label.configure(text="Incorrect IG username. Please double-check and try again.")
            return
        self.config_mgr.config["user_profile"] = {"name": name, "instagram": f"@{ig}"}
        self.config_mgr.save()
        self.completed = True
        self.destroy()

    def _on_close(self):
        self.completed = False
        self.destroy()
