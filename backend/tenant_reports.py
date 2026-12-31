"""Build saved analytics reports from selected database objects and columns."""
from datetime import datetime, date
from decimal import Decimal
from sqlalchemy import MetaData, Table, select, func
from reports import Reports, DEPENDENCIES
from tenant_store import object_id
from pipeline import period
from access import enforce

def date_grain(col,grain,dialect):
    formats={"day":"%Y-%m-%d","month":"%Y-%m-01","year":"%Y-01-01"}
    if grain not in formats: raise ValueError("Choose day, month or year grouping.")
    if dialect=="sqlite": return func.strftime(formats[grain],col)
    if dialect=="postgresql": return func.date_trunc(grain,col)
    if dialect=="mysql": return func.date_format(col,formats[grain])
    if dialect=="oracle": return func.trunc(col,{"day":"DD","month":"MM","year":"YYYY"}[grain])
    raise ValueError("Unsupported date grouping dialect.")

def build_report(repo, tid, connection, role, query, engine, question=""):
    definition=query["definition"]
    objects={o["id"]:o for o in repo.all(tid,"objects") if o["connection_id"]==connection["id"]}
    role=enforce.scope(role,definition)
    allowed=dict(role["objects"])
    derived_tables={}
    for derived in definition.get("derived",[]):
        name=derived["name"]
        oid="cte:"+name
        if oid in derived_tables: raise ValueError("Derived report names must be unique.")
        inner=build_report(repo,tid,connection,role,{"definition":derived["plan"]},engine,question)
        source=inner.cte(name) if derived.get("kind")=="cte" else inner.subquery(name)
        derived_tables[oid]=source
        objects[oid]={"columns":[{"name":c.name,"included":True} for c in source.c]}
        allowed[oid]=[c.name for c in source.c]
    def permitted(oid, name):
        obj=objects.get(oid)
        if not obj or oid not in allowed or name not in allowed[oid]:
            raise ValueError("A query column is not selected for this role.")
        if name not in {c["name"] for c in obj["columns"] if c["included"]}:
            raise ValueError("A query column is not enabled in the object explorer.")
        return obj
    if definition.get("type")=="legacy_report":
        mapping=connection.get("legacy_mapping")
        report=definition.get("report")
        if not mapping or report not in DEPENDENCIES:
            raise ValueError("This legacy report is unavailable on this connection.")
        for entity in DEPENDENCIES[report]:
            spec=mapping["entities"][entity]
            oid=object_id(connection["id"],spec.get("schema"),spec["table"],"table")
            for name in spec["columns"].values():
                permitted(oid,name)
        start,end=period(question)
        return Reports(engine,mapping).statement(report,start,end,100)
    if definition.get("type")!="builder":
        raise ValueError("Unknown report definition type.")
    metadata=MetaData()
    tables={}
    def table(oid):
        if oid not in objects or oid not in allowed:
            raise ValueError("A query object is not selected for this role.")
        if oid in derived_tables: return derived_tables[oid]
        if oid not in tables:
            obj=objects[oid]
            tables[oid]=Table(obj["name"],metadata,schema=obj.get("schema"),autoload_with=engine,resolve_fks=False)
            tables[oid]=enforce.secure(role,oid,tables[oid])
        return tables[oid]
    def column(oid,name):
        permitted(oid,name)
        return table(oid).c[name]
    root=definition.get("root")
    source=table(root)
    joined={root}
    for j in definition.get("joins",[]):
        left,right=j["left_object"],j["right_object"]
        if left not in joined or right in joined:
            raise ValueError("Join objects in order, starting from the root.")
        source=source.join(table(right),column(left,j["left_column"])==column(right,j["right_column"]))
        joined.add(right)
    fields=definition.get("fields",[])
    if not fields: raise ValueError("Select at least one output column.")
    outputs=[]
    groups=[]
    labels={}
    aggregated=False
    funcs={"sum":func.sum,"count":func.count,"avg":func.avg,"min":func.min,"max":func.max}
    for f in fields:
        oid=f["object_id"]
        if oid not in joined: raise ValueError("Join each output object first.")
        col=column(oid,f["column"])
        grain=f.get("grain")
        if grain:
            if grain not in ("day","month","year","quarter") or f.get("aggregation","none")!="none":
                raise ValueError("Choose a date grain on a non-aggregated column.")
            col=date_grain(col,grain,engine.dialect.name)
        agg=f.get("aggregation","none")
        alias=f.get("alias") or f["column"]
        if alias in labels: raise ValueError("Output aliases must be unique.")
        if agg=="none":
            expr=col
            groups.append(col)
        elif agg in funcs:
            expr=funcs[agg](col)
            aggregated=True
        else: raise ValueError("Unknown aggregation.")
        labels[alias]=expr.label(alias)
        outputs.append(labels[alias])
    stmt=select(*outputs).select_from(source)
    for f in definition.get("filters",[]):
        if f["object_id"] not in joined: raise ValueError("Join each filtered object first.")
        col=column(f["object_id"],f["column"])
        op=f.get("operator","eq")
        val=f.get("value")
        if op=="period":
            start,end=period(question)
            if start is None: start,end=period(str(val))
            if start is None: raise ValueError("Choose a supported time period.")
            stmt=stmt.where(col>=start,col<end)
            continue
        if op=="is_null":
            stmt=stmt.where(col.is_(None))
            continue
        try:
            typ=col.type.python_type
            if typ is datetime: val=datetime.fromisoformat(str(val))
            elif typ is date: val=date.fromisoformat(str(val))
            elif typ in (int,float,Decimal): val=typ(str(val))
        except (ValueError,TypeError,NotImplementedError):
            raise ValueError("Filter value does not match the column type.")
        ops={"eq":lambda:col==val,"ne":lambda:col!=val,"gt":lambda:col>val,
             "gte":lambda:col>=val,"lt":lambda:col<val,"lte":lambda:col<=val}
        if op not in ops: raise ValueError("Unknown filter operator.")
        stmt=stmt.where(ops[op]())
    if aggregated and groups: stmt=stmt.group_by(*groups)
    for h in definition.get("having",[]):
        if h.get("alias") not in labels or not aggregated: raise ValueError("Choose an aggregate output for HAVING.")
        expr=labels[h["alias"]].element
        value=h.get("value")
        try: value=Decimal(str(value))
        except Exception: raise ValueError("HAVING requires a numeric value.")
        ops={"eq":lambda:expr==value,"ne":lambda:expr!=value,"gt":lambda:expr>value,
             "gte":lambda:expr>=value,"lt":lambda:expr<value,"lte":lambda:expr<=value}
        if h.get("operator") not in ops: raise ValueError("Unknown HAVING operator.")
        stmt=stmt.having(ops[h["operator"]]())
    order=definition.get("order_by")
    if order:
        if order not in labels: raise ValueError("Order by an output alias.")
        stmt=stmt.order_by(labels[order].desc() if definition.get("descending") else labels[order].asc())
    limit=max(1,min(1000,int(definition.get("limit",100))))
    return stmt.limit(limit)

def execute(repo,tid,connection,role,query,question="",max_rows=100,timeout_seconds=30):
    from sqlalchemy import create_engine
    engine=create_engine(connection["url"],pool_pre_ping=True)
    try:
        definition=query["definition"]
        if definition.get("type")=="builder" and period(question)[0] is not None and not any(
            f.get("operator")=="period" for f in definition.get("filters",[])):
            raise ValueError("This report has no date filter for the requested period.")
        stmt=build_report(repo,tid,connection,role,query,engine,question)
        requested=100 if definition.get("type")=="legacy_report" else int(definition.get("limit",100))
        stmt=stmt.limit(max(1,min(requested,max_rows)))
        sql=str(stmt.compile(dialect=engine.dialect,compile_kwargs={"literal_binds":True}))
        with engine.connect() as c:
            import time
            from sqlalchemy import text
            raw=c.connection.driver_connection
            dialect=engine.dialect.name
            if dialect=="sqlite":
                deadline=time.monotonic()+timeout_seconds
                raw.set_progress_handler(lambda: int(time.monotonic()>deadline),1000)
            elif dialect=="postgresql":
                c.execute(text("select set_config('statement_timeout', :value, true)"),
                          {"value":str(timeout_seconds*1000)})
            elif dialect=="mysql":
                c.execute(text("SET SESSION MAX_EXECUTION_TIME = "+str(timeout_seconds*1000)))
            elif dialect=="oracle":
                raw.call_timeout=timeout_seconds*1000
            try:
                result=c.execute(stmt)
                cols=list(result.keys())
                def value(v):
                    if isinstance(v,Decimal): return float(v)
                    if isinstance(v,(datetime,date)): return v.isoformat()
                    return v
                rows=[{k:value(v) for k,v in row._mapping.items()} for row in result]
            finally:
                if dialect=="sqlite": raw.set_progress_handler(None,0)
        return {"sql":sql,"columns":cols,"rows":rows,"row_count":len(rows)}
    finally:
        engine.dispose()
