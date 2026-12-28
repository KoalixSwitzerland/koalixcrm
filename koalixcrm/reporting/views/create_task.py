# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import date
from typing import Any

from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.utils.translation import gettext as _

from koalixcrm.contracts.models.commercial_document import CommercialDocument
from koalixcrm.contracts.models.commercial_document_position import (
    CommercialDocumentPosition,
)
from koalixcrm.core.exceptions import *
from koalixcrm.djangoUserExtension.exceptions import *
from koalixcrm.global_support_functions import *
from koalixcrm.reporting.models.generic_project_link import GenericProjectLink
from koalixcrm.reporting.models.generic_task_link import GenericTaskLink
from koalixcrm.reporting.models.project import Project
from koalixcrm.reporting.models.task import Task


class CreateTaskView:

    @staticmethod
    def create_task_from_commercial_document_position(commercial_document_position: CommercialDocumentPosition,
                                                      user: Any,
                                                      document: CommercialDocument,
                                                      project: Project) -> None:
        """Creates the task of a position. A position that has a task is left alone,
        so that what users changed there stays."""
        position_type = ContentType.objects.get_for_model(CommercialDocumentPosition)
        if GenericTaskLink.objects.filter(content_type=position_type,
                                          object_id=commercial_document_position.pk).exists():
            return
        title = (commercial_document_position.description
                 or str(commercial_document_position.product_type
                        or _("Position %s") % commercial_document_position.position_number))
        task = Task.objects.create(
            title=limit_string_length(title, 30),
            project=project,
            description=commercial_document_position.description,
            last_status_change=date.today(),
            workspace=project.workspace,
        )
        for content_type, object_id in ((position_type, commercial_document_position.pk),
                                        (ContentType.objects.get_for_model(CommercialDocument), document.pk)):
            GenericTaskLink.objects.create(task=task, content_type=content_type, object_id=object_id,
                                           last_modified_by=user, workspace=project.workspace)

    @staticmethod
    def _project_of(document: CommercialDocument) -> Project | None:
        """The project already made for the document.

        Raises:
          ProjectNotUnique when the document leads to more than one project"""
        document_type = ContentType.objects.get_for_model(CommercialDocument)
        project_ids = set(GenericProjectLink.objects.filter(
            content_type=document_type, object_id=document.pk).values_list('project_id', flat=True))
        if not project_ids:
            project_ids = CreateTaskView._projects_of_the_tasks(document)
        if len(project_ids) > 1:
            raise ProjectNotUnique(document.pk)
        return Project.objects.get(pk=project_ids.pop()) if project_ids else None

    @staticmethod
    def _projects_of_the_tasks(document: CommercialDocument) -> set[int]:
        """For projects made without a project link. Their tasks are linked to the
        document and to a position of it, which may have been removed since. A link
        to the document alone, or to a position of another one, was made by hand."""
        document_tasks = GenericTaskLink.objects.filter(
            content_type=ContentType.objects.get_for_model(CommercialDocument),
            object_id=document.pk).values('task_id')
        position_links = list(GenericTaskLink.objects.filter(
            content_type=ContentType.objects.get_for_model(CommercialDocumentPosition),
            task_id__in=document_tasks).values_list('object_id', 'task__project_id'))
        documents_of_positions = dict(CommercialDocumentPosition._base_manager.filter(
            pk__in=[position for position, _project in position_links]).values_list('pk', 'commercial_document_id'))
        return {project for position, project in position_links
                if documents_of_positions.get(position, document.pk) == document.pk}

    @staticmethod
    @transaction.atomic
    def create_project_from_document(user: Any, document: CommercialDocument) -> Project:
        """The project of the document, a new one if it has none, with a task for
        every position that has no task yet."""
        project = CreateTaskView._project_of(document)
        if project is None:
            project_name = limit_string_length(document.contract.description, 30)
            project = Project.objects.create(project_manager=user,
                                             project_name=project_name,
                                             description=document.contract.description,
                                             default_template_set=document.contract.default_template_set,
                                             date_of_creation=date.today(),
                                             last_modification=date.today(),
                                             last_modified_by=user,
                                             default_currency=document.currency,
                                             workspace=document.workspace)
        GenericProjectLink.objects.get_or_create(
            project=project,
            content_type=ContentType.objects.get_for_model(CommercialDocument),
            object_id=document.pk,
            defaults={'last_modified_by': user, 'workspace': project.workspace})
        for commercial_document_position in CommercialDocumentPosition.objects.filter(commercial_document=document):
            CreateTaskView.create_task_from_commercial_document_position(commercial_document_position,
                                                                         user,
                                                                         document,
                                                                         project)
        return project

    @staticmethod
    def create_project(calling_model_admin: Any, request: Any, document: CommercialDocument, redirect_to: str) -> Any:
        """This method creates tasks from the positions of a commercial document

            Args:
              calling_model_admin (ModelAdmin):  The calling ModelAdmin must be provided for error message response.
              request: The request User is to know where to save the error message
              document (CommercialDocument):  The model from which a tasks shall be created
              redirect_to (str): String that describes to where the method should redirect in case of an error

            Returns:
              HTTpResponseRedirect when not successful

            Raises:
              raises Http404 exception if anything goes wrong"""
        try:
            project = CreateTaskView.create_project_from_document(request.user, document)
            calling_model_admin.message_user(request, _("Successfully created Project and Tasks for this contract"))
            response = HttpResponseRedirect('/admin/reporting/' +
                                            project.__class__.__name__.lower() +
                                            '/' +
                                            str(project.id))
        except ProjectNotUnique:
            calling_model_admin.message_user(
                request, _("This document is linked to several projects. Keep one project link, then try again."),
                level=messages.ERROR)
            response = HttpResponseRedirect(request.get_full_path())
        except (TemplateSetMissing,
                UserExtensionMissing,
                UserExtensionEmailAddressMissing,
                UserExtensionPhoneAddressMissing) as e:
            if isinstance(e, UserExtensionMissing):
                return render(request, 'crm/admin/exception.html')
            elif isinstance(e, UserExtensionEmailAddressMissing):
                return render(request, 'crm/admin/exception.html')
            else:
                raise Http404
        return response
