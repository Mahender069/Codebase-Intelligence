# Evaluation fixture

This deliberately small Python repository is owned by this project and is used only
to validate evidence-grounded codebase question answering. It contains no executable
setup scripts or external dependencies.

The fixture follows a chunking and search service from configuration, through
indexing and background storage, to retrieval and answer generation. Dataset
evidence points to source lines; the evidence is not included in the query sent to
the system under evaluation.
