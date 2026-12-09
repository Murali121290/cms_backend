
# pyrefly: ignore [missing-import]
from pydantic_settings import BaseSettings
from functools import lru_cache
from typing import Optional

from app.core.paths import UPLOADS_DIR

LANGUAGE_MAP = {
    'af': 'Afrikaans', 'ar': 'Arabic', 'bg': 'Bulgarian', 'bn': 'Bengali',
    'ca': 'Catalan', 'cs': 'Czech', 'cy': 'Welsh', 'da': 'Danish', 'de': 'German',
    'el': 'Greek', 'en': 'English', 'es': 'Spanish', 'et': 'Estonian', 'fa': 'Persian',
    'fi': 'Finnish', 'fr': 'French', 'gu': 'Gujarati', 'he': 'Hebrew', 'hi': 'Hindi',
    'hr': 'Croatian', 'hu': 'Hungarian', 'id': 'Indonesian', 'it': 'Italian',
    'ja': 'Japanese', 'kn': 'Kannada', 'ko': 'Korean', 'lt': 'Lithuanian',
    'lv': 'Latvian', 'mk': 'Macedonian', 'ml': 'Malayalam', 'mr': 'Marathi',
    'ne': 'Nepali', 'nl': 'Dutch', 'no': 'Norwegian', 'pa': 'Punjabi',
    'pl': 'Polish', 'pt': 'Portuguese', 'ro': 'Romanian', 'ru': 'Russian',
    'sk': 'Slovak', 'sl': 'Slovenian', 'sq': 'Albanian', 'sv': 'Swedish',
    'sw': 'Swahili', 'ta': 'Tamil', 'te': 'Telugu', 'th': 'Thai',
    'tl': 'Tagalog', 'tr': 'Turkish', 'uk': 'Ukrainian', 'ur': 'Urdu',
    'vi': 'Vietnamese', 'zh-cn': 'Chinese (Simplified)', 'zh-tw': 'Chinese (Traditional)'
}

class Settings(BaseSettings):
    PROJECT_NAME: str = "Publishing CMS"
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = "changeme_in_production_secret_key_12345"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    APP_TIMEZONE: str = "Asia/Kolkata"
    
    HOST_DOMAIN: str = "localhost"
    HOST_PORT: int = 8085
    
    DATABASE_URL: str = "postgresql://user:password@localhost/cms_db"
    PEOPLEHUB_DATABASE_URL: str = "postgresql://postgres:password@localhost:5435/peoplehub_db"
    UPLOAD_FOLDER: str = str(UPLOADS_DIR)
    REDIS_URL: str = "redis://localhost:6379/0"
    INDESIGN_SERVER_URL: str = "http://10.1.6.24:5555"
    WORD_TO_XML_SERVER_URL: str = ""
    WORD_TO_XML_TIMEOUT_SECONDS: int = 3600
    PDF2XML_API_URL: str = "http://10.1.6.181:8087/convert"
    PDF2XML_TIMEOUT_SECONDS: int = 1800
    PDF2XML_CONNECT_TIMEOUT_SECONDS: int = 30
    ALLOWED_ORIGINS: list[str] = [
        "http://localhost:8085",
        "http://localhost:8080",
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:8085",
        "http://127.0.0.1:8080",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
        "http://10.1.1.18:8085",
        "http://10.1.1.18",
        "https://10.1.1.18:8085",
        "https://10.1.1.18",
    ]

    # Optional external AI Structuring service integration (disabled by default)
    # When AI_STRUCTURING_BASE_URL is set, the StructuringEngine can offload structuring
    # to an external service and pull the processed DOCX back into the CMS.
    AI_STRUCTURING_BASE_URL: str = ""
    AI_STRUCTURING_API_KEY: str = ""
    AI_STRUCTURING_DOCUMENT_TYPE: str = "Academic Document"
    AI_STRUCTURING_USE_MARKERS: bool = False
    AI_STRUCTURING_POLL_INTERVAL_SECONDS: int = 2
    AI_STRUCTURING_MAX_WAIT_SECONDS: int = 900
    AI_STRUCTURING_REQUEST_TIMEOUT_SECONDS: int = 30

    # External PPH Server processing integration settings
    PPH_ENABLED: bool = False
    PPH_BASE_URL: str = "http://[IP_ADDRESS]"
    PPH_USERNAME: str = "admin"
    PPH_PASSWORD: str = "Murali@12"
    PPH_MAX_WAIT_SECONDS: int = 4500   # 75 min — covers worst-case 1-hour jobs with headroom
    PPH_POLL_INTERVAL_SECONDS: int = 20  # Poll every 20s; jobs run 30-60 min so 2s is excessive

    # Journal production (JATS) integration settings
    # When set, Stage 4 sends the edited DOCX to the Windows XSLT server (docx_to_jats.xslt);
    # otherwise, or if the server fails, the built-in XHTML -> JATS converter is used.
    JATS_XSLT_URL: str = ""
    JATS_XSLT_NAME: str = "docx_to_jats.xslt"
    JATS_XSLT_TIMEOUT_SECONDS: int = 300
    # InDesign Server endpoint for journal articles (JATS + journal template -> INDD/IDML/PDF).
    JOURNAL_INDESIGN_ENDPOINT: str = "/convert-jats-to-indesign"

    # UMLS / NLM Medical Terminology API integration settings
    UMLS_API_KEY: str = ""
    UMLS_BASE_URL: str = "https://uts-ws.nlm.nih.gov/rest"

    # Merriam-Webster Collegiate Dictionary API — authoritative spelling
    # verification layer for the Language-Editing typo detector. When a key
    # is configured and ``MERRIAM_WEBSTER_ENABLED`` is True, candidate typos
    # that survive the local FP-suppression chain are verified against MW:
    # confirmed-valid words suppress the typo finding, confirmed-invalid
    # words carry MW's suggestions alongside pyspellchecker's. Blank key
    # (the default) → module is a no-op and the pipeline runs exactly as
    # before. The key is backend-only — it never reaches the frontend or a
    # client response.
    MERRIAM_WEBSTER_API_KEY: str = ""
    MERRIAM_WEBSTER_BASE_URL: str = "https://www.dictionaryapi.com/api/v3/references/collegiate/json/"
    MERRIAM_WEBSTER_TIMEOUT_SECONDS: int = 8
    MERRIAM_WEBSTER_ENABLED: bool = False
    # Cache TTL for MW verdicts in Redis (30 days by default — a word's
    # dictionary status is effectively stable). Set to 0 to disable Redis
    # caching; L1 process-local cache still applies.
    MERRIAM_WEBSTER_REDIS_TTL_SECONDS: int = 60 * 60 * 24 * 30

    REF_TARGET_STYLE: str = "APA"   # AMA, APA, CGRN

    SMTP_FROM: str = "inkflow-noreply@example.com"
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 25
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_USE_TLS: bool = False
    SMTP_USE_SSL: bool = False

    # Books on Demand (BOD) FTP Settings
    BOD_FTP_HOST: str = ""
    BOD_FTP_FALLBACK_HOSTS: str = ""
    BOD_FTP_PORT: int = 21
    BOD_FTP_TIMEOUT: int = 15
    BOD_FTP_WATCH_ENABLED: bool = True
    BOD_FTP_WATCH_CRON_MINUTES: str = "5,15,25,35,45,55"
    BOD_FTP_USE_TLS: bool = True
    BOD_FTP_PASSIVE: bool = True
    BOD_FTP_SSL_VERIFY: bool = False
    BOD_FTP_CA_FILE: str = ""
    BOD_FTP_USERNAME: str = ""
    BOD_FTP_PASSWORD: str = ""
    BOD_FTP_BASE_PATH: str = "Input"
    BOD_FTP_DAILY_SUBDIR_FORMAT: str = "frontlist_%Y_%m_%d"
    BOD_FTP_PRODUCTION_PATH: Optional[str] = None
    BOD_FTP_DELIVERY_PATH: str = "Delivery"
    BOD_FTP_DELIVERY_SUBDIR_FORMAT: str = "dispatch_%Y_%m_%d"
    BOD_MANAGER_EMAIL: str = ""
    BOD_CUSTOMER_EMAIL: str = ""
    # Comma-separated CC list for the BOD daily receipt summary and CSV acknowledgement emails
    BOD_CC_EMAILS: str = ""
    BOD_DAILY_SUMMARY_TIME: Optional[str] = None
    BOD_CUSTOM_STAGES: str = "Add job,Job Analysis,Production,QC,Ready to Dispatch,Archive"

    def __init__(self, **values):
        super().__init__(**values)
        # Dynamically append host domain/port to ALLOWED_ORIGINS
        host_origin = f"http://{self.HOST_DOMAIN}"
        if self.HOST_PORT not in (80, 443):
            host_origin = f"http://{self.HOST_DOMAIN}:{self.HOST_PORT}"
        
        host_origin_https = f"https://{self.HOST_DOMAIN}"
        if self.HOST_PORT not in (80, 443):
            host_origin_https = f"https://{self.HOST_DOMAIN}:{self.HOST_PORT}"
            
        for origin in [host_origin, host_origin_https, f"http://{self.HOST_DOMAIN}", f"https://{self.HOST_DOMAIN}"]:
            if origin not in self.ALLOWED_ORIGINS:
                self.ALLOWED_ORIGINS.append(origin)

    class Config:
        env_file = (".env", ".env.local")  # .env.local overrides .env (last wins in pydantic-settings v2)
        extra = "ignore"

@lru_cache()
def get_settings():
    return Settings()
