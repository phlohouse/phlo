{#- Managed by phlo; rewritten when it changes, so edits here are lost.
    In a phlo run on a branch (a write-audit-publish run), a source declared on
    the lakehouse catalog (database: iceberg) reads the run's branch, like ref()
    does, instead of the published tables. Outside phlo it changes nothing.
    To route sources yourself, define your own `source` macro and delete this file. -#}
{% macro source(source_name, table_name) %}
  {%- set relation = builtins.source(source_name, table_name) -%}
  {%- set lakehouse = var('phlo_lakehouse_catalog', none) -%}
  {%- if lakehouse and relation.database == lakehouse and target.database != lakehouse -%}
    {%- do return(relation.replace_path(database=target.database)) -%}
  {%- endif -%}
  {%- do return(relation) -%}
{% endmacro %}
