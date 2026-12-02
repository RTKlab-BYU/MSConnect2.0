import os

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.environ.get("HYE_BASE_DIR", PROJECT_DIR)
INPUT_DIR = os.environ.get(
    "HYE_INPUT_DIR",
    os.path.join(BASE_DIR, "input2") if "HYE_BASE_DIR" in os.environ else os.path.join(PROJECT_DIR, "test_files"),
)
OUTPUT_DIR = os.environ.get(
    "HYE_OUTPUT_DIR",
    os.path.join(BASE_DIR, "HYE", "protein_analysis_results")
    if "HYE_BASE_DIR" in os.environ
    else os.path.join(INPUT_DIR, "output"),
)
DB_PATH = os.environ.get("HYE_DB_PATH") or os.path.join(OUTPUT_DIR, "protein_analysis.db")
TARGET_CONCENTRATIONS = [
    value.strip()
    for value in os.environ.get("HYE_TARGET_CONCENTRATIONS", "5ng,250pg,10ng").split(",")
    if value.strip()
]
