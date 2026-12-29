"""A change to the project's models that can be tried, reviewed, put live and undone.

Someone writes a change on a page. The API keeps it in ``.phlo/state/changes``,
and nothing about the live project moves (:mod:`phlo.changes.records`). A try
builds it in a copy of the project's files and a copy of the lakehouse
(:mod:`phlo.changes.copy_of_project`). Putting it live writes the files on the
host, which also keeps what they said before (:mod:`phlo.changes.live`), so that
undoing it writes them back.
"""
