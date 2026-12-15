"""
Wer ist gerade angemeldet und zu welcher Werkstatt gehoert er?

Vorlaeufig (bis zum Login in Baustein 6): immer die erste Werkstatt.
"""

from fastapi import Depends, HTTPException
from sqlmodel import Session, select

from app.datenbank import hole_session
from app.modelle import Werkstatt


def aktuelle_werkstatt(session: Session = Depends(hole_session)) -> Werkstatt:
    werkstatt = session.exec(select(Werkstatt).order_by(Werkstatt.id)).first()
    if werkstatt is None:
        raise HTTPException(404, "Noch keine Werkstatt angelegt")
    return werkstatt
