---
layout: page
title: Blog
permalink: /blog.html
---

{% for post in site.posts %}
- [{{ post.title }}]({{ post.url | relative_url }}) ({{ post.date | date: "%-d %B %Y" }})
{% endfor %}
