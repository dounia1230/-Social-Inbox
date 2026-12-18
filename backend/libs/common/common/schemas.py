"""Base class for every JSON payload exchanged with the frontend.

The frontend expects camelCase (`receivedAt`, `accessToken`) while Python code
uses snake_case. `to_camel` converts automatically; `populate_by_name` lets us
still build the objects with snake_case names in Python.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,  # allows CamelModel.model_validate(orm_object)
    )
