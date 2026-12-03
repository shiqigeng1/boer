"""SPARQL templates used for RDF readback and runtime query artifacts."""

EVIDENCE_QUERY = """PREFIX np: <http://www.nanopub.org/nschema#>
PREFIX prov: <http://www.w3.org/ns/prov#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX oa: <http://www.w3.org/ns/oa#>
PREFIX dct: <http://purl.org/dc/terms/>
SELECT ?publication ?id ?statement ?subject ?relation ?object ?edition ?source ?quote ?locator ?start ?end ?creator WHERE {
  GRAPH ?head {
    ?publication a np:Nanopublication ; np:hasAssertion ?a ;
                 np:hasProvenance ?p ; np:hasPublicationInfo ?i .
  }
  GRAPH ?a {
    ?claim a rdf:Statement ; rdf:value ?statement ; dct:identifier ?id ;
           rdf:subject/rdfs:label ?subject ; rdf:predicate ?relation ; rdf:object/rdfs:label ?object .
  }
  GRAPH ?p {
    ?a prov:wasDerivedFrom ?edition .
    ?claim prov:wasDerivedFrom ?anchor .
    ?anchor oa:hasSource/prov:wasDerivedFrom ?edition ; oa:hasSelector/oa:exact ?quote ;
            oa:hasSelector ?position ; dct:description ?locator .
    ?position oa:start ?start ; oa:end ?end .
    OPTIONAL { ?edition dct:source ?published }
  }
  BIND(COALESCE(?published, ?edition) AS ?source)
  GRAPH ?i { ?publication dct:creator ?creator . }
} ORDER BY ?id ?locator ?quote ?start
"""

QUANTITIES_QUERY = """PREFIX np: <http://www.nanopub.org/nschema#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX c: <urn:nanopub-skill:v1:>
PREFIX prov: <http://www.w3.org/ns/prov#>
PREFIX oa: <http://www.w3.org/ns/oa#>
PREFIX dct: <http://purl.org/dc/terms/>
SELECT ?id ?appliesTo ?metric ?role ?operator ?value ?unit ?quote ?locator ?source ?creator WHERE {
  GRAPH ?head { ?pub np:hasAssertion ?a ; np:hasProvenance ?p ; np:hasPublicationInfo ?i . }
  GRAPH ?a {
    ?claim dct:identifier ?id ; c:quantity ?q .
    ?q c:applies_to ?appliesTo ; c:role ?role ; c:operator ?operator ; rdf:value ?value ; c:unit ?unit .
    OPTIONAL { ?q c:metric ?metric }
  }
  GRAPH ?p {
    ?q prov:wasDerivedFrom ?anchor .
    ?anchor oa:hasSelector/oa:exact ?quote ; dct:description ?locator ;
            oa:hasSource/prov:wasDerivedFrom ?edition .
    ?a prov:wasDerivedFrom ?edition .
    OPTIONAL { ?edition dct:source ?published }
  }
  BIND(COALESCE(?published, ?edition) AS ?source)
  GRAPH ?i { ?pub dct:creator ?creator }
} ORDER BY ?id ?appliesTo ?metric ?role ?value ?locator ?quote
"""
