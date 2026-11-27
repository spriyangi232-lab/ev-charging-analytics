{# Generic test: fails for every row where the expression is false.
   Usage in a schema file:
     - expression_is_true:
         arguments: {expression: "energy_kwh >= 0", where_clause: "..."} #}
{% test expression_is_true(model, expression, column_name=none, where_clause="1=1") %}
select * from {{ model }}
where ({{ where_clause }}) and not ({{ expression }})
{% endtest %}
