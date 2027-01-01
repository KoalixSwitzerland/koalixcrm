<?xml version="1.0" encoding="UTF-8"?>
<xsl:stylesheet version="1.0"
     xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
     xmlns:fo="http://www.w3.org/1999/XSL/Format">
<xsl:decimal-format name="english" decimal-separator="." grouping-separator=","/>
<xsl:variable name="money" select="&quot;#,##0.00&quot;"/>

<xsl:attribute-set name="cell">
  <xsl:attribute name="border">0.5pt solid black</xsl:attribute>
  <xsl:attribute name="padding">2.5pt</xsl:attribute>
</xsl:attribute-set>

<xsl:template match="koalixaccountingbalacesheet">
  <fo:root font-family="BitstreamVeraSans" font-size="9pt">
    <fo:layout-master-set>
      <fo:simple-page-master master-name="simple" page-height="29.7cm" page-width="21cm"
                    margin-top="1.5cm" margin-bottom="0.5cm" margin-left="1.5cm" margin-right="1.5cm">
        <fo:region-body margin-top="4.5cm" margin-bottom="1.5cm"/>
        <fo:region-before extent="4.5cm"/>
        <fo:region-after extent="1.5cm"/>
      </fo:simple-page-master>
    </fo:layout-master-set>
    <fo:page-sequence master-reference="simple">
      <fo:static-content flow-name="xsl-region-before">
        <fo:block border-bottom="0.5pt solid black" padding-bottom="3pt">
          <xsl:if test="string(headerpicture)">
            <fo:external-graphic src="{headerpicture}" content-width="6.0cm"/>
          </xsl:if>
        </fo:block>
        <fo:block font-size="13pt" font-weight="bold" space-before="0.5cm">
          <xsl:text>Balance sheet</xsl:text>
          <xsl:if test="string(organisationname)"> of <xsl:value-of select="organisationname"/></xsl:if>
        </fo:block>
        <xsl:if test="string(periodEnd)">
          <fo:block font-size="10pt" space-before="0.1cm">
            <xsl:value-of select="periodTitle"/>
            <xsl:text>, </xsl:text>
            <xsl:text>as of </xsl:text>
            <xsl:call-template name="date"><xsl:with-param name="iso" select="periodEnd"/></xsl:call-template>
          </fo:block>
        </xsl:if>
      </fo:static-content>
      <fo:static-content flow-name="xsl-region-after">
        <fo:block font-size="8pt" border-top="0.5pt solid black" padding-top="5pt" text-align="end">
          <xsl:text>Page </xsl:text><fo:page-number/>/<fo:page-number-citation ref-id="last-page"/>
        </fo:block>
      </fo:static-content>
      <fo:flow flow-name="xsl-region-body">
        <xsl:variable name="assets" select="sum(Account[@accountType='A']/currentValue)"/>
        <xsl:variable name="liabilities" select="sum(Account[@accountType='L']/currentValue)"/>
        <!-- The result of earlier periods that no booking has moved to the equity yet. -->
        <xsl:variable name="earlier"
                      select="round(($assets - $liabilities - TotalProfitLoss) * 100) div 100"/>
        <xsl:call-template name="accounts">
          <xsl:with-param name="title">Assets</xsl:with-param>
          <xsl:with-param name="type">A</xsl:with-param>
          <xsl:with-param name="total" select="$assets"/>
        </xsl:call-template>
        <xsl:call-template name="accounts">
          <xsl:with-param name="title">Liabilities and equity</xsl:with-param>
          <xsl:with-param name="type">L</xsl:with-param>
          <xsl:with-param name="total" select="$liabilities + $earlier + TotalProfitLoss"/>
          <xsl:with-param name="earlier" select="$earlier"/>
          <xsl:with-param name="result" select="TotalProfitLoss"/>
        </xsl:call-template>
        <fo:block id="last-page"/>
      </fo:flow>
    </fo:page-sequence>
  </fo:root>
</xsl:template>

<!-- One table of accounts with its total; the liabilities also show the results. -->
<xsl:template name="accounts">
  <xsl:param name="title"/>
  <xsl:param name="type"/>
  <xsl:param name="total"/>
  <xsl:param name="earlier" select="0"/>
  <xsl:param name="result"/>
  <fo:block font-size="11pt" font-weight="bold" space-before="0.7cm" space-after="0.2cm" keep-with-next="always">
    <xsl:value-of select="$title"/>
  </fo:block>
  <fo:table table-layout="fixed" width="18cm">
    <fo:table-column column-width="3cm"/>
    <fo:table-column column-width="11cm"/>
    <fo:table-column column-width="4cm"/>
    <fo:table-header font-weight="bold">
      <fo:table-row>
        <fo:table-cell xsl:use-attribute-sets="cell"><fo:block>Account</fo:block></fo:table-cell>
        <fo:table-cell xsl:use-attribute-sets="cell"><fo:block>Name</fo:block></fo:table-cell>
        <fo:table-cell xsl:use-attribute-sets="cell"><fo:block text-align="end">Amount CHF</fo:block></fo:table-cell>
      </fo:table-row>
    </fo:table-header>
    <fo:table-body>
      <xsl:for-each select="Account[@accountType=$type]">
        <xsl:sort select="AccountNumber" data-type="number"/>
        <xsl:call-template name="row">
          <xsl:with-param name="number" select="AccountNumber"/>
          <xsl:with-param name="name" select="accountName"/>
          <xsl:with-param name="amount" select="currentValue"/>
        </xsl:call-template>
      </xsl:for-each>
      <xsl:if test="$earlier != 0">
        <xsl:call-template name="row">
          <xsl:with-param name="name">Result of earlier periods (not booked yet)</xsl:with-param>
          <xsl:with-param name="amount" select="$earlier"/>
        </xsl:call-template>
      </xsl:if>
      <xsl:if test="string($result)">
        <xsl:call-template name="row">
          <xsl:with-param name="name">
            <xsl:choose>
              <xsl:when test="$result &lt; 0">Loss of the period</xsl:when>
              <xsl:otherwise>Profit of the period</xsl:otherwise>
            </xsl:choose>
          </xsl:with-param>
          <xsl:with-param name="amount" select="$result"/>
        </xsl:call-template>
      </xsl:if>
      <xsl:call-template name="row">
        <xsl:with-param name="name" select="concat('Total ', $title)"/>
        <xsl:with-param name="amount" select="$total"/>
        <xsl:with-param name="weight">bold</xsl:with-param>
      </xsl:call-template>
    </fo:table-body>
  </fo:table>
</xsl:template>

<xsl:template name="row">
  <xsl:param name="number"/>
  <xsl:param name="name"/>
  <xsl:param name="amount"/>
  <xsl:param name="weight">normal</xsl:param>
  <fo:table-row keep-together.within-page="always" font-weight="{$weight}">
    <fo:table-cell xsl:use-attribute-sets="cell"><fo:block><xsl:value-of select="$number"/></fo:block></fo:table-cell>
    <fo:table-cell xsl:use-attribute-sets="cell"><fo:block><xsl:value-of select="$name"/></fo:block></fo:table-cell>
    <fo:table-cell xsl:use-attribute-sets="cell">
      <fo:block text-align="end"><xsl:value-of select="format-number($amount, $money, 'english')"/></fo:block>
    </fo:table-cell>
  </fo:table-row>
</xsl:template>
<xsl:template name="date">
  <xsl:param name="iso"/>
  <xsl:value-of select="concat(substring($iso, 9, 2), '.', substring($iso, 6, 2), '.', substring($iso, 1, 4))"/>
</xsl:template>
</xsl:stylesheet>
