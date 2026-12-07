# constants.py - жүйе бойынша ортақ тұрақтылар
CATEGORY_NAMES = {
    "science": "Ғылыми қызмет",
    "olympiad": "Олимпиада / байқау",
    "project": "IT-жоба / стартап",
    "social": "Қоғамдық белсенділік",
}
LEVEL_NAMES = {
    "university": "Университеттік",
    "regional": "Өңірлік",
    "republican": "Республикалық",
    "international": "Халықаралық",
}

ROLES = ("student", "teacher", "admin")
STAFF_ROLES = ("teacher", "admin")

STUDENT_DOC_STATUSES = {"draft", "submitted"}
ALL_DOC_STATUSES = STUDENT_DOC_STATUSES | {"accepted", "revise"}
