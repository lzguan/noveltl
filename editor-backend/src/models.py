"""
This module provides global db models.
"""
# ruff: noqa: F401

from src.auth import models as _auth_models
from src.autolabels import models as _autolabel_models
from src.files import models as _file_models
from src.filters import models as _filter_models
from src.labels import models as _label_models
from src.languages import models as _language_models
from src.memory import models as _memory_models
from src.memory import shadow_models as _memory_shadow_models
from src.memory.plugins.conventions import models as _convention_models
from src.memory.plugins.glossary import models as _glossary_models
from src.memory.plugins.translations import models as _term_translation_models
from src.model_base import Base as Base
from src.novels import models as _novel_models
from src.publishing import models as _publishing_models
from src.translations import models as _translation_models
