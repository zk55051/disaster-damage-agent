R1. Choose the perception tool by the modalities in Sample Metadata: optical pre-disaster image + optical post-disaster image -> seg_building_damage; optical pre-disaster image + SAR post-disaster image -> seg_building_damage_opt_sar.
R2. pre_image_path must be the pre-disaster image and post_image_path must be the post-disaster image.
R3. Damage classes: use the class mapping returned by the perception tool (its "classes" output). For building damage masks: 1 = intact, 2 = partially damaged, 3 = totally destroyed, 0 = background. Always pass "classes" as a non-empty list of integers; an empty list counts every non-zero pixel.
R4. pixel_size_m must be the pixel_size_m given in Sample Metadata for the image the mask was derived from (the pre-disaster image for seg_building_damage and seg_building_damage_opt_sar). Do not use the "Spatial resolution" mentioned in tool descriptions.
R5. Statistics and vector tools must take the handle produced by the step that computed the layer you mean (for example the mask from the perception step), never a raw input image.
R6. Vectors derived from a PNG mask are in pixel coordinates. Do not intersect them with world-coordinate layers (for example OSM layers) unless both are in the same coordinate frame.
R7. A count of damaged buildings is the number of connected damaged regions (polygons) in the mask, not an exact number of buildings.
R8. Evidence: in task_submit_answer, give for every numeric answer field the handle of the tool output value that supports it, written as "@s<step>.<key>" (for example "@s2.count" or "@s3.area_m2"). For a field you leave null, write "reason:<short reason>".
R9. Do not ask the user questions. Use only the provided tools.
