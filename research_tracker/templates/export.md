# {{ project['title'] }}

**Stage:** {{ project['status'] }}{% if project['tags'] %} · **Tags:** {{ project['tags'] }}{% endif %}

{{ project['summary'] }}
{% for key in order %}{% set ent = entities[key] %}{% if data[key] %}

## {{ ent.plural }}
{% for item in data[key] %}
- **{{ item[ent.title_field]|replace('\n', ' ') }}**{% for f in ent.fields if f.name != ent.title_field and item[f.name] not in (none, '') %}{% if f.type == 'ref' %}
  - {{ f.label }}: {{ refs[f.ref].get(item[f.name], '?')|replace('\n', ' ') }}{% elif f.type == 'checkbox' %}
  - {{ f.label }}: {{ 'yes' if item[f.name] else 'no' }}{% else %}
  - {{ f.label }}: {{ item[f.name]|string|replace('\n', ' ') }}{% endif %}{% endfor %}
{% endfor %}{% endif %}{% endfor %}

## Timeline
{% for t in timeline %}
- {{ t['date'] }} [{{ t['kind'] }}] {{ t['text'] }}{% if t['hours'] %} ({{ '%g'|format(t['hours']) }} h){% endif %}{% endfor %}
