"""Strict public slots and the four fixed G0 templates (05 §4)."""

import json
import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationInfo, field_validator, model_validator


class SlotModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Statistic(SlotModel):
    template: Literal["count", "area"]
    classes: list[StrictInt] = Field(min_length=1)

    @field_validator("classes")
    @classmethod
    def legal_classes(cls, value):
        if any(v not in {1, 2, 3} for v in value):
            raise ValueError("classes must belong to the building damage schema")
        return value


class Ratio(SlotModel):
    template: Literal["ratio"]
    numerator: Statistic
    denominator: Statistic


class Facility(Statistic):
    template: Literal["facility_overlap"]
    layer: str


Slot = Annotated[Statistic | Ratio | Facility, Field(discriminator="template")]


class G0Slots(SlotModel):
    fields: dict[str, Slot]
    unsupported: list[str]

    @model_validator(mode="after")
    def exact_coverage(self, info: ValidationInfo):
        context = info.context or {}
        names = list(self.fields) + self.unsupported
        if len(names) != len(set(names)):
            raise ValueError("every answer field must appear exactly once")
        if "answer_fields" in context and set(names) != set(context["answer_fields"]):
            raise ValueError("slot fields must exactly cover answer_fields")
        for slot in self.fields.values():
            if isinstance(slot, Facility) and slot.layer not in context.get("vector_handles", set()):
                raise ValueError("facility layer must be a public input vector handle")
        return self

    @classmethod
    def parse(cls, text: str, answer_fields: dict, vector_handles: set[str]):
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON key")
                result[key] = value
            return result
        def nonfinite(_):
            raise ValueError("nonfinite JSON")
        value = json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)
        return cls.model_validate(value, context={"answer_fields": answer_fields,
                                                 "vector_handles": vector_handles})


class TemplateFailure(ValueError):
    """A fixed workflow could not compute this field; safe reason only."""


class Templates:
    def __init__(self, call, mask: str, pixel_size_m: float):
        self.call, self.mask, self.gsd = call, mask, pixel_size_m
        self.statistics: dict[tuple, dict | TemplateFailure] = {}

    async def statistic(self, slot: Statistic) -> dict:
        # A count and an area with the same selection are distinct statistics.
        key = (self.mask, tuple(sorted(set(slot.classes))), slot.template)
        if key not in self.statistics:
            alias = "ras_vectorize" if slot.template == "count" else "ras_area"
            try:
                self.statistics[key] = await self.call(alias, mask_path=self.mask,
                    pixel_size_m=self.gsd, classes=list(key[1]))
            except TemplateFailure as exc:
                self.statistics[key] = exc
        if isinstance(self.statistics[key], TemplateFailure):
            raise self.statistics[key]
        return self.statistics[key]

    @staticmethod
    def value(obs: dict, key: str) -> tuple[int | float, str]:
        value = obs["result"].get(key)
        if type(value) not in {int, float} or not math.isfinite(value):
            raise TemplateFailure("missing_statistic")
        return value, f"@s{obs['step']}.{key}"

    async def execute(self, slot: Slot) -> tuple[int | float, str]:
        if isinstance(slot, Facility):
            vector = await self.statistic(Statistic(template="count", classes=slot.classes))
            obs = await self.call("vec_intersect", vector_a_path=vector["result"]["vector_path"],
                                  vector_b_path=slot.layer, pixel_size_m=self.gsd)
            return self.value(obs, "intersecting_b_count")
        if isinstance(slot, Ratio):
            a = self.value(await self.statistic(slot.numerator),
                           "count" if slot.numerator.template == "count" else "area_m2")[0]
            b = self.value(await self.statistic(slot.denominator),
                           "count" if slot.denominator.template == "count" else "area_m2")[0]
            return self.value(await self.call("calc_div", a=a, b=b), "ratio")
        obs = await self.statistic(slot)
        return self.value(obs, "count" if slot.template == "count" else "area_m2")
